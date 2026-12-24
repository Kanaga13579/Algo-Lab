"""Export the last N days of M1, M5 and M15 bars from a logged-in MT5 terminal into CSV files that the
replay reads: <SYMBOL>_<TF>.csv with columns time,open,high,low,close,tick_volume.

Run on Windows Python (the MetaTrader5 package imports only there), or in the Codespaces Wine prefix:
    scripts/wine/wine_python.sh <path-to>/export_history.py --days 90
Writes to --out (default: a staging folder next to this script). To update the repo's data/, pass
--out /workspaces/Algo-Lab/data. Existing files are merged with the new bars (new bars win on the same time) and
the previous file is kept as <name>.csv.bak first.

Time convention: the existing data/ CSVs are UTC. Checked on the overlap: shifting the raw broker bars back by
exactly 2 h matched every close. So by default this script converts broker time to UTC with
config/live.json server_utc_offset_hours. --raw keeps broker time (do not use it for data/).
Note: algolab/bridge/windows_sync.py writes RAW broker time, which is inconsistent with data/.
"""
import argparse
import json
import shutil
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import MetaTrader5 as mt5
import numpy as np
import pandas as pd

TF = {"M1": mt5.TIMEFRAME_M1, "M5": mt5.TIMEFRAME_M5, "M15": mt5.TIMEFRAME_M15, "M30": mt5.TIMEFRAME_M30,
      "H1": mt5.TIMEFRAME_H1, "H4": mt5.TIMEFRAME_H4, "D1": mt5.TIMEFRAME_D1, "W1": mt5.TIMEFRAME_W1,
      "MN1": mt5.TIMEFRAME_MN1}
COLS = ["time", "open", "high", "low", "close", "tick_volume"]


def fetch_max(symbol, tf, bars, now):
    # Count-based request: returns the newest `bars` bars the terminal holds (its Max bars setting caps this, 100000
    # by default). A timeframe the terminal has not loaded yet answers "Call failed" for a while; retry, then give up.
    for attempt in range(1, 16):
        rates = mt5.copy_rates_from(symbol, TF[tf], now, bars)
        if rates is not None and len(rates) > 0:
            return rates
        print(f"  {symbol} {tf}: attempt {attempt} gave no bars ({mt5.last_error()}); retrying", flush=True)
        time.sleep(15)
    return None


def fetch_full(symbol, tf, bars, now, max_batches=50):
    # The newest batch is one count request (at most `bars` bars). Then walk back: each request is anchored on the
    # oldest bar held so far, until a batch comes back short (the broker has no older bars). That reaches the
    # server's first bar, which one count request does not (it stops at `bars`). Measured on the test terminal
    # (EURUSD): M5 +1210 bars, M15 and H1 about +1000 bars beyond a single 99000-bar request.
    first = fetch_max(symbol, tf, bars, now)
    if first is None:
        return None
    parts = [first]
    for _ in range(max_batches - 1):
        if len(parts[-1]) < bars:
            break                                             # the last batch was short: nothing older
        oldest = datetime.fromtimestamp(int(parts[-1]["time"][0]), tz=timezone.utc).replace(tzinfo=None)
        batch = mt5.copy_rates_from(symbol, TF[tf], oldest, bars)
        if batch is None or len(batch) == 0:
            break
        parts.append(batch)
    return np.concatenate(parts)


def export(symbol, tf, days, out_dir, utc, offset_h, bars=0):
    # The MetaTrader5 API takes naive datetimes in UTC; timezone-aware values give "Invalid params".
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    rates, used = None, None
    if bars:
        rates = fetch_full(symbol, tf, bars, now)
        used = f"{len(rates)} bars" if rates is not None else None
    else:
        # The terminal refuses ranges beyond its history depth ("Invalid params"; M1 90 days failed on the test
        # terminal while 60 days worked). Step down and report the window actually used. Never silent.
        for d in [x for x in (days, 60, 45, 30) if x <= days]:
            rates = mt5.copy_rates_range(symbol, TF[tf], now - timedelta(days=d), now)
            if rates is not None and len(rates) > 0:
                used = d
                break
        if used != days and used is not None:
            print(f"  {symbol} {tf}: requested {days} days, terminal gave {used} days", flush=True)
    if rates is None or len(rates) == 0:
        raise RuntimeError(f"{symbol} {tf}: no bars ({mt5.last_error()}). Check the terminal's Max bars in chart "
                           "(Tools > Options > Charts) and that the symbol is in Market Watch.")
    df = pd.DataFrame(rates)
    t = df["time"] - (offset_h * 3600 if utc else 0)        # epoch seconds; UTC unless --raw
    df["time"] = pd.to_datetime(t, unit="s")
    df = df[COLS].drop_duplicates("time").sort_values("time")
    path = out_dir / f"{symbol}_{tf}.csv"
    existing = path.exists() and path.stat().st_size > 0       # an empty placeholder file has no bars to merge
    if existing:
        old = pd.read_csv(path, parse_dates=["time"])
        both = old.merge(df, on="time", suffixes=("_old", "_new"))
        same = both[[c + s for c in ("open", "high", "low", "close") for s in ("_old", "_new")]]
        mism = int(sum((both[c + "_old"] - both[c + "_new"]).abs().gt(1e-9).sum() for c in ("open", "high", "low", "close")))
        print(f"  overlap with existing {path.name}: {len(both)} bars, {mism} OHLC mismatches")
        df = pd.concat([old, df]).drop_duplicates("time", keep="last").sort_values("time")
    if path.exists():
        shutil.copy2(path, path.with_suffix(".csv.bak"))      # previous version kept before overwrite
    df.to_csv(path, index=False)
    print(f"  {path.name}: {len(df)} rows, {df['time'].min()} .. {df['time'].max()}")
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--tfs", nargs="+", default=["M1", "M5", "M15"], choices=sorted(TF))
    ap.add_argument("--bars", type=int, default=0,
                    help="export the broker's full history per timeframe, walking back from the newest N bars per request (99000 fits the terminal's 100000 Max bars)")
    ap.add_argument("--out", default=str(Path(__file__).parent / "staging"))
    ap.add_argument("--repo", default="/workspaces/Algo-Lab", help="repo root (symbols come from config/ops.json)")
    ap.add_argument("--raw", action="store_true", help="keep broker server time (not for data/)")
    ap.add_argument("--offset-hours", type=float, default=None,
                    help="broker offset; default config/live.json server_utc_offset_hours")
    ap.add_argument("--symbols", default=None,
                    help="comma-separated symbols, e.g. EURUSD,GBPUSD,USDJPY; default config/ops.json symbols")
    args = ap.parse_args()
    if args.symbols:
        symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    else:
        symbols = json.loads((Path(args.repo) / "config" / "ops.json").read_text())["symbols"]
    if args.offset_hours is None:
        args.offset_hours = float(json.loads((Path(args.repo) / "config" / "live.json").read_text())["server_utc_offset_hours"])
    utc = not args.raw
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if not mt5.initialize():
        sys.exit(f"MT5 not initialised: {mt5.last_error()}. Log in to the terminal first.")
    try:
        for s in symbols:
            if not mt5.symbol_select(s, True):
                sys.exit(f"{s}: not available in Market Watch")
            for tf in args.tfs:
                export(s, tf, args.days, out, utc, args.offset_hours, args.bars)
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    main()
