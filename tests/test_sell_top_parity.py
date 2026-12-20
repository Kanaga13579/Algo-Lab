"""ocl_top_sell non-vacuous parity (plan rev 2): on the real GBPUSD windows where the SELL path emits orders (found by
a search of every 10th window, recorded below), the SELL orders equal the BUY counterpart (ocl_top) on the reflected
frames K - x, with prices and HTF levels reflected and distances, lots, ids and attribution equal. The cycle output is
checked too, so the chain is covered end to end, not only the last step.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from algolab.backtest.engine import atr as atr_series
from algolab.backtest.engine import load_csv
from algolab.framework.strategies.ladder.book import LotSpec
from algolab.framework.strategies.seq import cycle as C
from algolab.framework.strategies.seq import ladder_feed as LF
from tests.test_sell_cycle_parity import K, _reflect

REAL = Path(__file__).resolve().parent.parent / "data"
SPEC = LotSpec(contract_size=100_000, lot_step=0.01, min_lot=0.01, max_lots=50.0, rate=1.0)
# GBPUSD bars where ocl_top_sell emits orders (search over every 10th window; see docs/plans).



GBPUSD_HITS = [
    ("2026-11-15 22:45:00", "2026-11-16 13:30:00", "2026-11-16 12:02:00"),
    ("2026-11-15 22:45:00", "2026-11-16 13:30:00", "2026-11-16 12:03:00"),
    ("2026-11-15 22:45:00", "2026-11-16 13:30:00", "2026-11-16 12:44:00"),
    ("2026-11-15 22:45:00", "2026-11-16 13:30:00", "2026-11-16 13:16:00"),
    ("2026-11-15 22:45:00", "2026-11-16 13:30:00", "2026-11-16 13:17:00"),
]


def _atr_map(df):
    s = atr_series(df, 14).dropna()
    return {t: float(v) for t, v in s.items()}


def _load(sym):
    p = REAL / f"{sym}_M15.csv"
    if not p.exists():
        pytest.skip(f"{sym} not in data/")
    return load_csv(REAL / f"{sym}_M15.csv"), load_csv(REAL / f"{sym}_H1.csv"), load_csv(REAL / f"{sym}_M1.csv")


def _window(m15, h1, m1, start, end, touch):
    mtf = m15[(m15.index >= start) & (m15.index <= end)].iloc[-60:]
    htf = h1[h1.index <= end].iloc[-40:]
    ltf = m1[(m1.index > mtf.index[0]) & (m1.index <= touch)].iloc[-200:]
    return mtf, htf, ltf


def test_ocl_top_sell_orders_mirror_ocl_top_on_real_gbpusd_windows():
    m15, h1, m1 = _load("GBPUSD")
    checked = 0
    for start, end, touch in GBPUSD_HITS:
        mtf, htf, ltf = _window(m15, h1, m1, pd.Timestamp(start), pd.Timestamp(end), pd.Timestamp(touch))
        kw = dict(equity=10_000, spec=SPEC, allocation_pct=2.5, buffer_room=0.02,
                  atr_by_time=_atr_map(ltf), htf_atr_by_time=_atr_map(htf))
        ev_s = C.run("ocl_top_sell", mtf, htf, ltf)
        C.clear_scan_memo(); C.clear_ltf_runs(forget_disk=True)
        ev_b = C.run("ocl_top", _reflect(mtf), _reflect(htf), _reflect(ltf))
        C.clear_scan_memo(); C.clear_ltf_runs(forget_disk=True)
        assert ev_s is not None and ev_b is not None, touch
        assert [e[-1] for e in ev_s.tree_events] == [e[-1] for e in ev_b.tree_events], touch
        s = LF.newest_orders("ocl_top_sell", mtf, htf, ltf, **kw)
        b = LF.newest_orders("ocl_top", _reflect(mtf), _reflect(htf), _reflect(ltf),
                             **{**kw, "atr_by_time": _atr_map(_reflect(ltf)), "htf_atr_by_time": _atr_map(_reflect(htf))})
        assert len(s) == len(b) and len(s) > 0, touch
        for x, y in zip(s, b):
            assert x.ocl_id == y.ocl_id and x.tier == y.tier, touch
            assert x.price == pytest.approx(K - y.price, abs=1e-12), touch
            assert x.htf_low == pytest.approx(K - y.htf_low, abs=1e-12), touch
            assert x.stop == pytest.approx(y.stop, abs=1e-12) and x.lots == pytest.approx(y.lots, abs=1e-12), touch
            assert x.attr == y.attr, touch
            assert x.price < x.htf_low, touch
        checked += len(s)
    assert checked > 0
