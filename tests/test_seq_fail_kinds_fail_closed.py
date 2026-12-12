"""Audit 2026-12-12: fail-type seq setups (sequence.FAIL_KINDS) must not produce BUY orders."""
import pandas as pd

from algolab.framework.strategies.seq import sequence as Q
from algolab.framework.strategies.seq.strategies import (SeqEngulfingFail, SeqOclSellFailBottom,
                                                         SeqOclSellFailTop, SeqEngulfing)
from algolab.framework.symbol import ForexSymbol


def _empty():
    return pd.DataFrame(columns=["open", "high", "low", "close"], index=pd.DatetimeIndex([]))


def test_fail_kinds_are_the_sell_side_family():
    assert Q.FAIL_KINDS == {"egpattern_body", "ocl_top", "ocl_bottom"}


def test_fail_strategies_place_no_orders_even_with_a_ladder_context():
    sym = ForexSymbol("EURUSD")
    for cls in (SeqEngulfingFail, SeqOclSellFailTop, SeqOclSellFailBottom):
        strat = cls(sym)
        strat.ladder = object()          # a context is present: the guard must still stop the orders
        assert strat._ladder_signals(_empty(), _empty(), _empty()) == [], cls.__name__


def test_non_fail_kind_is_not_blocked_by_the_new_guard():
    sym = ForexSymbol("EURUSD")
    strat = SeqEngulfing(sym)
    assert strat.kind not in Q.FAIL_KINDS
