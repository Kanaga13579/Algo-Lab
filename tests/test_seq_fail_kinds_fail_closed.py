"""Fail-type seq setups (sequence.FAIL_KINDS). Owner, 2026-12-15: they are BUY setups and use the BUY funnel; with no
pattern in the bars they place nothing. The BUY path itself is tested in test_seq_fail_buy_path.py."""
import pandas as pd

from algolab.framework.strategies.seq import sequence as Q
from algolab.framework.strategies.seq.strategies import (SeqEngulfingFail, SeqOclSellFailBottom,
                                                         SeqOclSellFailTop, SeqEngulfing)
from algolab.framework.symbol import ForexSymbol


def _empty():
    return pd.DataFrame(columns=["open", "high", "low", "close"], index=pd.DatetimeIndex([]))


def test_fail_kinds_set_is_unchanged():
    assert Q.FAIL_KINDS == {"egpattern_body", "ocl_top", "ocl_bottom"}


def test_fail_strategies_place_nothing_without_a_pattern_in_the_bars():
    sym = ForexSymbol("EURUSD")
    for cls in (SeqEngulfingFail, SeqOclSellFailTop, SeqOclSellFailBottom):
        strat = cls(sym)
        strat.ladder = object()          # a context is present, but there are no bars and no pattern
        assert strat._ladder_signals(_empty(), _empty(), _empty()) == [], cls.__name__


def test_non_fail_kind_is_not_blocked_by_the_new_guard():
    sym = ForexSymbol("EURUSD")
    strat = SeqEngulfing(sym)
    assert strat.kind not in Q.FAIL_KINDS
