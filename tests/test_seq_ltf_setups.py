"""LTF setups by kind (owner decision): buy kinds use only the 3-candle and 4-candle break OCL.
Sell-fail kinds use the sell-OCL fail. Engulfing is never an LTF setup."""
import pandas as pd
import pytest

from algolab.framework.strategies.seq import patterns as P


def _frame(rows):
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"],
                        index=pd.date_range("2026-01-01", periods=len(rows), freq="5min"))


BUY = [(1.1000, 1.1005, 1.0970, 1.0980),   # C1 red
       (1.0960, 1.0975, 1.0930, 1.0935),   # C2 red, open 1.0960
       (1.0930, 1.0990, 1.0925, 1.0985)]   # C3 green, closes above 1.0960


def test_three_candle_break_is_an_ltf_setup_for_buy_kinds():
    got = P.ltf_patterns_for_kind("ocl_key", _frame(BUY), 2)
    assert [o["break"] for o in got] == ["3-candle"]


@pytest.mark.parametrize("kind", ["egpattern_open", "egpattern_body", "ocl_key"])
def test_buy_kinds_all_use_the_same_buy_ocl_filter(kind):
    assert [o["break"] for o in P.ltf_patterns_for_kind(kind, _frame(BUY), 2)] == ["3-candle"]


def test_four_candle_break_is_an_ltf_setup():
    assert "4-candle" in P.LTF_BUY_BREAKS and "3-candle" in P.LTF_BUY_BREAKS


def test_five_candle_break_is_not_an_ltf_setup():
    assert "5-candle" not in P.LTF_BUY_BREAKS


def test_engulfing_is_never_an_ltf_setup():
    engulf = [(1.0960, 1.0975, 1.0930, 1.0935),   # red
              (1.0930, 1.0990, 1.0925, 1.0985)]   # green engulf
    for kind in P.LTF_OCL_FOR_KIND:
        assert all(o["break"] != "engulf" for o in P.ltf_patterns_for_kind(kind, _frame(engulf), 1))


def test_sell_fail_kinds_use_only_the_sell_fail_ocl():
    sell = [(1.0930, 1.0955, 1.0925, 1.0950),   # C1 green
            (1.0960, 1.0990, 1.0955, 1.0985),   # C2 green, open 1.0960
            (1.0985, 1.0990, 1.0940, 1.0945)]   # C3 red, closes below 1.0960
    for kind in ("ocl_top", "ocl_bottom"):
        got = P.ltf_patterns_for_kind(kind, _frame(sell), 2)
        assert all("bottom_level" in o for o in got)
        assert [o["break"] for o in P.ltf_patterns_for_kind("ocl_key", _frame(sell), 2)] == []
