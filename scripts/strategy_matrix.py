"""Strategy x symbol matrix on the REAL CSVs in data/ (read-only; writes only to --out).

Refuses to run a combination whose CSVs are missing: the replay would otherwise fall back to synthetic bars without a
word. Each result file records the data source, so a synthetic run can never be mistaken for a real one.

    PYTHONPATH=src python scripts/strategy_matrix.py --symbols EURUSD,GBPUSD --types seq_engulfing --out reports/matrix
"""
from __future__ import annotations

import argparse
import copy
import json
import logging
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _summary(report: dict) -> dict:
    tr = report.get("trade_attribution", [])
    wins = [t for t in tr if t["pnl"] > 0]
    losses = [t for t in tr if t["pnl"] <= 0]
    gross_w = sum(t["pnl"] for t in wins)
    gross_l = -sum(t["pnl"] for t in losses)
    by = defaultdict(lambda: {"n": 0, "wins": 0, "pnl": 0.0, "r": 0.0})
    for t in tr:
        a = t.get("attr", {})
        for key in (f"ltf={a.get('ltf')}", f"tier={a.get('tier')}", f"exit={t.get('reason')}",
                    f"ltf_ocl={str(a.get('ltf_ocl', '')).split('|')[-1]}"):
            b = by[key]
            b["n"] += 1
            b["wins"] += t["pnl"] > 0
            b["pnl"] += t["pnl"]
            b["r"] += t.get("r") or 0.0
    return {
        "trades": len(tr),
        "wins": len(wins),
        "win_rate": round(len(wins) / len(tr), 3) if tr else None,
        "net": round(sum(t["pnl"] for t in tr), 2),
        "profit_factor": round(gross_w / gross_l, 3) if gross_l > 0 else None,
        "avg_r": round(sum(t.get("r") or 0.0 for t in tr) / len(tr), 3) if tr else None,
        "by_ltf_tier_exit_pattern": {k: {**v, "pnl": round(v["pnl"], 2), "r": round(v["r"], 3)}
                                     for k, v in sorted(by.items())},
        "refusals": report.get("reasons", {}),
    }


def run_one(sym: str, st_type: str, cfg: dict, out: Path, prop: bool, balance: float,
            overrides: dict | None = None) -> dict:
    from algolab.framework import e2e

    entry = next(e for e in cfg["strategies"] if e["type"] == st_type)
    tfs = sorted({entry["params"][k] for k in ("htf", "mtf", "ltf")})
    missing = [f"{sym}_{tf}.csv" for tf in tfs if not (ROOT / "data" / f"{sym}_{tf}.csv").exists()]
    if missing:
        return {"symbol": sym, "type": st_type, "status": "skipped", "missing_csv": missing}
    fcfg = copy.deepcopy(cfg)
    for e in fcfg["strategies"]:
        e["enabled"] = e["type"] == st_type
        e.pop("symbol", None)                  # the matrix tests every symbol; the config's GBPUSD key is lifted here
        if e["type"] == st_type and overrides:
            e["params"].update(overrides)      # a variant, e.g. {"hm_gate": False} (2026-12-18 edge test)
    t0 = time.time()
    with tempfile.TemporaryDirectory() as td:
        rep = e2e.run_e2e([sym], data_dir=ROOT / "data", prop_enabled=prop, balance=balance,
                          out_dir=Path(td), strategy_types=(st_type,), framework_cfg=fcfg)
    src = str(rep.get("data", ""))
    if not src.startswith("CSV"):
        return {"symbol": sym, "type": st_type, "status": "REFUSED_NOT_REAL_DATA", "source": src}
    res = {"symbol": sym, "type": st_type, "status": "ok", "source": src, "tfs": tfs,
           "prop": prop, "seconds": round(time.time() - t0, 1), "bars": rep.get("bars"),
           "passed_checks": rep.get("passed")}
    res.update(_summary(rep))
    res["funnel"] = rep.get("funnel")          # the gate and event counts for this cell (2026-12-18)
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="EURUSD,GBPUSD,USDJPY,AUDUSD,XAUUSD")
    ap.add_argument("--types", default="seq_engulfing,seq_engulfing_fail,seq_ocl,seq_ocl_sell_fail_top,"
                                        "seq_ocl_sell_fail_bottom")
    ap.add_argument("--out", default=str(ROOT / "reports" / "matrix"))
    ap.add_argument("--prop", action="store_true", help="apply the prop rules (default: personal account)")
    ap.add_argument("--balance", type=float, default=10000.0)
    ap.add_argument("--set", default="", help="strategy params for this run, e.g. hm_gate=false,catch_up_bars=300")
    args = ap.parse_args(argv)
    overrides = {}
    for item in [x for x in args.set.split(",") if x]:
        k, v = item.split("=")
        overrides[k.strip()] = (v.strip().lower() == "true") if v.strip().lower() in ("true", "false") else (
            float(v) if "." in v or "e" in v.lower() else int(v))
    logging.disable(logging.WARNING)
    sys.path.insert(0, str(ROOT / "src"))
    cfg = json.loads((ROOT / "config" / "framework.json").read_text())
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for st_type in [t for t in args.types.split(",") if t]:
        for sym in [s for s in args.symbols.split(",") if s]:
            res = run_one(sym, st_type, cfg, out, args.prop, args.balance, overrides)
            (out / f"{st_type}__{sym}.json").write_text(json.dumps(res, indent=1, default=str))
            line = (f"{st_type:<26}{sym:<8}{res['status']:<12}"
                    + (f"trades={res.get('trades')} net={res.get('net')} pf={res.get('profit_factor')} "
                       f"win={res.get('win_rate')} s={res.get('seconds')}" if res["status"] == "ok"
                       else str(res.get("missing_csv") or res.get("source"))))
            print(line, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
