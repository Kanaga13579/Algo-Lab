"""Strategy-level SELL smoke and parity (plan rev 2, Step 4b): the five SELL strategies, run through signal_frames on
real EURUSD touch bars, emit SELL signals only, with the stop above the entry and the entry below the HTF high. The BUY
strategy on the reflected frames emits the same number of signals at reflected prices.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

import pytest

from algolab.backtest.engine import load_csv
from algolab.framework.strategies.ladder.book import LotSpec
from algolab.framework.strategies.seq import strategies as S
from algolab.framework.strategies.seq.strategies import LadderContext
from tests.test_sell_cycle_parity import K, PAIRS, _reflect, _windows
from tests.test_sell_orders_parity import _touch_bars

REAL = Path(__file__).resolve().parent.parent / "data"
SPEC = LotSpec(contract_size=100_000, lot_step=0.01, min_lot=0.01, max_lots=50.0, rate=1.0)
CLASS = {"egpattern_open_sell": S.SeqEngulfingSell, "ocl_key_sell": S.SeqOclSell,
         "egpattern_body_sell": S.SeqEngulfingFailSell, "ocl_top_sell": S.SeqOclBuyFailTop,
         "ocl_bottom_sell": S.SeqOclBuyFailBottom}
BUY_CLASS = {"egpattern_open_sell": S.SeqEngulfing, "ocl_key_sell": S.SeqOcl,
             "egpattern_body_sell": S.SeqEngulfingFail, "ocl_top_sell": S.SeqOclSellFailTop,
             "ocl_bottom_sell": S.SeqOclSellFailBottom}
_SIGNALS: dict = {}


def _real(name):
    path = REAL / name
    if not path.exists():
        pytest.skip(f"{name} not in data/")
    return load_csv(path)


def _strategy(cls, tfs):
    st = cls("EURUSD", htf=tfs["htf"], mtf=tfs["mtf"], ltf=tfs["ltf"])
    st.hm_gate = False                                    # the momentum gate is not what this test checks
    st.ladder = LadderContext(equity=1_000_000, spec=SPEC, allocation_pct=2.5, atr_multiplier=1.0,
                              target_rr=2.0, trail_enabled=True, buffer_room=0.02)
    return st


TFS = {"htf": "H1", "mtf": "M15", "ltf": "M1"}


@pytest.mark.parametrize("buy_kind,sell_kind", PAIRS)
def test_sell_strategy_emits_sell_signals_and_mirrors_buy(buy_kind, sell_kind):
    m15, h1, m1 = _real("EURUSD_M15.csv"), _real("EURUSD_H1.csv"), _real("EURUSD_M1.csv")
    sell_st, buy_st = _strategy(CLASS[sell_kind], TFS), _strategy(BUY_CLASS[sell_kind], TFS)
    count = 0
    from algolab.framework.strategies.seq import cycle as C
    for i, mtf, htf, ltf in _windows(m15, h1, m1, stride=10):
        for t in _touch_bars(sell_kind, mtf, htf, ltf):
            # the strategy's closed() drops the forming bar, so the window keeps one bar after the touch
            m1_t = m1[m1.index <= t + pd.Timedelta(minutes=1)].iloc[-220:]
            frames = {"H1": h1[h1.index <= mtf.index[-1]].iloc[-40:], "M15": mtf,
                      "M1": m1_t}
            C.clear_scan_memo()
            C.clear_ltf_runs(forget_disk=True)
            s_out = sell_st.signal_frames(frames)
            C.clear_scan_memo()
            C.clear_ltf_runs(forget_disk=True)
            rev = {"H1": _reflect(frames["H1"]), "M15": _reflect(frames["M15"]), "M1": _reflect(frames["M1"])}
            b_out = buy_st.signal_frames(rev)
            s_list = s_out or []
            b_list = b_out or []
            assert len(s_list) == len(b_list), (i, t, sell_kind)
            for x, y in zip(s_list, b_list):
                assert x["side"] == "SELL" and y["side"] == "BUY", (i, t)
                assert x["sl"] > x["entry"], "a SELL's stop is above its entry"
                assert x["entry"] < x["htf_low"], "a SELL entry is below the HTF high"
                assert x["entry"] == pytest.approx(K - y["entry"], abs=1e-12), (i, t)
                assert x["htf_low"] == pytest.approx(K - y["htf_low"], abs=1e-12), (i, t)
                assert x["sl"] == pytest.approx(K - y["sl"], abs=1e-12), (i, t)
                assert x["lots"] == pytest.approx(y["lots"], abs=1e-12), (i, t)
                count += 1
    _SIGNALS[sell_kind] = count


def test_sell_strategies_emit_signals_on_real_history():
    if not _SIGNALS:
        pytest.skip("run the strategy smoke tests first")
    assert sum(1 for v in _SIGNALS.values() if v > 0) >= 2, _SIGNALS
