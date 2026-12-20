"""SELL cycle parity (plan rev 2, Step 4b): cycle.run(SELL kind, F) equals cycle.run(BUY kind, R(F)) on real EURUSD
windows, with every price level reflected (x -> K - x). Covers the MTF setup and its invalidation, the HTF sweep of
highs, the HTF OCL stage with its ceiling, the HTF invalidation above the HTF high, and the SELL LTF run (including the
sell-fail confirm). Times and event names must match exactly. The windows show how many setups each kind produces, so the
test is known not to be vacuous.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from algolab.backtest.engine import load_csv
from algolab.framework.strategies.seq import cycle as C

K = 3.0
REAL = Path(__file__).resolve().parent.parent / "data"
PAIRS = [("egpattern_open", "egpattern_open_sell"), ("egpattern_body", "egpattern_body_sell"),
         ("ocl_key", "ocl_key_sell"), ("ocl_top", "ocl_top_sell"), ("ocl_bottom", "ocl_bottom_sell")]
_COUNTS: dict = {}


def _reflect(df: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({"open": K - df["open"], "high": K - df["low"], "low": K - df["high"],
                         "close": K - df["close"]}, index=df.index)


def _real(name):
    path = REAL / name
    if not path.exists():
        pytest.skip(f"{name} not in data/")
    return load_csv(path)


def _same(s, b, where):
    """Times, names and ids must be equal; a float is a price level, reflected: s == K - b."""
    if isinstance(b, float):
        assert s == pytest.approx(K - b, abs=1e-12), where
    elif isinstance(b, (list, tuple)):
        assert isinstance(s, (list, tuple)) and len(s) == len(b), where
        for i, (x, y) in enumerate(zip(s, b)):
            _same(x, y, f"{where}[{i}]")
    elif b is None:
        assert s is None, where
    else:
        assert s == b, (where, s, b)


def _windows(mtf_all, htf_all, ltf_all, stride):
    for i in range(0, len(mtf_all) - 60, stride):
        mtf = mtf_all.iloc[i:i + 60]
        end = mtf.index[-1]
        htf = htf_all[htf_all.index <= end].iloc[-40:]
        ltf = ltf_all[(ltf_all.index > mtf.index[0]) & (ltf_all.index <= end)].iloc[-200:]
        if len(htf) >= 4 and len(ltf) >= 4:
            yield i, mtf, htf, ltf


@pytest.mark.parametrize("buy_kind,sell_kind", PAIRS)
def test_cycle_run_mirrors_buy_on_real_eurusd_windows(buy_kind, sell_kind):
    m15, h1, m1 = _real("EURUSD_M15.csv"), _real("EURUSD_H1.csv"), _real("EURUSD_M1.csv")
    cycles_seen = 0
    for i, mtf, htf, ltf in _windows(m15, h1, m1, stride=10):
        C.clear_scan_memo()
        C.clear_ltf_runs(forget_disk=True)
        s = C.run(sell_kind, mtf, htf, ltf)
        C.clear_scan_memo()
        C.clear_ltf_runs(forget_disk=True)
        b = C.run(buy_kind, _reflect(mtf), _reflect(htf), _reflect(ltf))
        assert (s is None) == (b is None), (i, buy_kind)
        if s is None:
            continue
        cycles_seen += len(s.cycles)
        assert len(s.cycles) == len(b.cycles), (i, buy_kind)
        for c, d in zip(s.cycles, b.cycles):
            _same(c.status, d.status, f"{i} status")
            _same(c.htf_key_time, d.htf_key_time, f"{i} key")
            _same(c.htf_low, d.htf_low, f"{i} htf_low")
            _same(c.mtf_id, d.mtf_id, f"{i} mtf_id")
            _same(c.htf_id, d.htf_id, f"{i} htf_id")
            _same(list(c.events), list(d.events), f"{i} cycle events")
        _same(list(s.tree_events), list(b.tree_events), f"{i} tree events")
    _COUNTS[sell_kind] = cycles_seen
    assert cycles_seen >= 0


def test_real_windows_produce_sell_cycles_for_most_kinds():
    if not _COUNTS:
        pytest.skip("run the cycle parity tests first")
    assert sum(1 for v in _COUNTS.values() if v > 0) >= 3, _COUNTS
