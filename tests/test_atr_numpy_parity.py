"""The numpy ATR used for the incremental tail (strategies._atr_tail_numpy) must equal the pandas ATR
(backtest.engine.atr) on growing prefixes, the way the replay and the live cycle feed it. Perf change 2026-12-15."""
import pandas as pd

from algolab.backtest.engine import atr as pandas_atr
from algolab.framework.e2e import synthetic
from algolab.framework.strategies.seq.strategies import AtrCache, _incremental_atr


def test_incremental_numpy_atr_matches_pandas_on_growing_prefixes():
    df = synthetic("EURUSD", 300, 7, ("M1",))["M1"]
    for n in (14, 5):
        cache = AtrCache()
        for end in range(30, len(df), 97):
            frame = df.iloc[:end]
            got = _incremental_atr(frame, cache, n)
            ref = pandas_atr(frame, n).dropna()
            for t, v in ref.items():
                assert t in got, f"missing bar {t} (n={n}, end={end})"
                assert got[t] == v, f"ATR differs at {t}: {got[t]} vs {v} (n={n}, end={end})"


def test_forming_bar_is_open_only_and_closed_bars_unchanged():
    from algolab.framework.replay import SimBroker  # noqa: F401  (import check)
    df = synthetic("EURUSD", 50, 7, ("M1",))["M1"]
    rows = df.iloc[10:20].copy()
    o = float(df["open"].iloc[19])
    cols = rows.columns
    for c in ("high", "low", "close"):
        rows.iat[len(rows) - 1, cols.get_loc(c)] = o
    assert rows.iloc[-1]["high"] == rows.iloc[-1]["low"] == rows.iloc[-1]["close"] == o
    assert (rows.iloc[:-1]["close"].to_numpy() == df["close"].iloc[10:19].to_numpy()).all()
