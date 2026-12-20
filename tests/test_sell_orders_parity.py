"""SELL order parity (plan rev 2, Step 4b): newest_orders(SELL kind, F) equals newest_orders(BUY kind, K - F) on real
EURUSD windows. Prices and levels are reflected (x -> K - x); distances (stop, lots), tiers, ids and attribution are
equal. The stop buffer is left out on purpose: D1 defines the buffer on |price|, so it is not reflection-exact. ATR is
a true-range distance, which is reflection-invariant, so the ATR inputs are the same on both sides.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from algolab.backtest.engine import atr as atr_series
from algolab.backtest.engine import load_csv
from algolab.framework.strategies.ladder.book import LotSpec
from algolab.framework.strategies.seq import ladder_feed as LF
from tests.test_sell_cycle_parity import K, PAIRS, _reflect, _windows

REAL = Path(__file__).resolve().parent.parent / "data"
SPEC = LotSpec(contract_size=100_000, lot_step=0.01, min_lot=0.01, max_lots=50.0, rate=1.0)
_ORDERS: dict = {}


def _atr_map(df):
    s = atr_series(df, 14).dropna()
    return {t: float(v) for t, v in s.items()}


def _real(name):
    path = REAL / name
    if not path.exists():
        pytest.skip(f"{name} not in data/")
    return load_csv(path)


TOUCH = ("ltf_agg_touch", "ltf_cons_touch")


def _touch_bars(kind, mtf, htf, ltf):
    """LTF bars where the cycle touches an OCL (the only bars where an order can form). The window ends on each one."""
    from algolab.framework.strategies.seq import cycle as C
    C.clear_scan_memo()
    C.clear_ltf_runs(forget_disk=True)
    ev = C.run(kind, mtf, htf, ltf)
    if ev is None:
        return []
    return sorted({e[-1] for e in ev.tree_events if e[0] in TOUCH})


@pytest.mark.parametrize("buy_kind,sell_kind", PAIRS)
def test_newest_orders_mirror_on_real_eurusd_windows(buy_kind, sell_kind):
    m15, h1, m1 = _real("EURUSD_M15.csv"), _real("EURUSD_H1.csv"), _real("EURUSD_M1.csv")
    placed = 0
    for i, mtf, htf, ltf in _windows(m15, h1, m1, stride=10):
        for t in _touch_bars(sell_kind, mtf, htf, ltf):
            ltf_t = ltf[ltf.index <= t]
            kw = dict(equity=10_000, spec=SPEC, allocation_pct=2.5, buffer_room=0.02, atr_by_time=_atr_map(ltf_t),
                      htf_atr_by_time=_atr_map(htf))
            s = LF.newest_orders(sell_kind, mtf, htf, ltf_t, **kw)
            b = LF.newest_orders(buy_kind, _reflect(mtf), _reflect(htf), _reflect(ltf_t),
                                 **{**kw, "atr_by_time": _atr_map(_reflect(ltf_t)),
                                    "htf_atr_by_time": _atr_map(_reflect(htf))})
            assert len(s) == len(b), (i, t, buy_kind)
            for x, y in zip(s, b):
                assert x.ocl_id == y.ocl_id and x.tier == y.tier, (i, t, buy_kind)
                assert x.price == pytest.approx(K - y.price, abs=1e-12), (i, t, buy_kind)
                assert x.htf_low == pytest.approx(K - y.htf_low, abs=1e-12), (i, t, buy_kind)
                assert x.stop == pytest.approx(y.stop, abs=1e-12), (i, t, buy_kind)   # distance, not a level
                assert x.lots == pytest.approx(y.lots, abs=1e-12), (i, t, buy_kind)
                assert x.attr == y.attr, (i, t, buy_kind)
                assert x.price < x.htf_low, (i, t, "a SELL entry is below the HTF low (refused above it)")
            placed += len(s)
    _ORDERS[sell_kind] = placed


def test_sell_orders_are_placed_on_real_windows_for_most_kinds():
    if not _ORDERS:
        pytest.skip("run the order parity tests first")
    assert sum(1 for v in _ORDERS.values() if v > 0) >= 2, _ORDERS
