"""Stop rule (owner, 2026-12-17): the HTF low is invalidated only when an HTF candle CLOSES below it. An M1 close, or a
wick, does not stop the group. Each closed HTF bar is checked once. Groups saved without an HTF timeframe keep the old
M1-close rule."""
import pytest

from algolab.framework.protect import Protection
from algolab.framework.strategies.ladder.group import PositionGroup

HTF_LOW = 1.0950


def group(htf="M5", target_rr=3.0):
    g = PositionGroup(group_id="g1", symbol="EURUSD", htf_low=HTF_LOW,
                      protection=Protection(breakeven_rr=1.5, atr_multiplier=2.0, atr_trail_enabled=True),
                      target_rr=target_rr, pip=0.0001, htf=htf)
    g.add_fill(ticket=1, lots=0.1, price=1.1000)
    return g


def test_an_m1_close_below_the_htf_low_does_not_stop_the_group():
    g = group()
    assert g.on_closed_bar(high=1.0990, close=1.0940, atr=0.001, stop_close=None, stop_bar=None) is None
    assert g.open_lots > 0


def test_an_htf_close_below_the_htf_low_stops_the_group():
    g = group()
    why = g.on_closed_bar(high=1.0990, close=1.0940, atr=0.001, stop_close=1.0940, stop_bar="2026-12-17 10:00")
    assert why == "SL"
    assert g.closed


def test_an_htf_close_above_the_htf_low_does_not_stop_the_group():
    g = group()
    assert g.on_closed_bar(high=1.0990, close=1.0960, atr=0.001, stop_close=1.0960, stop_bar="2026-12-17 10:00") is None
    assert g.open_lots > 0


def test_each_htf_bar_is_checked_once():
    g = group()
    g.on_closed_bar(high=1.0990, close=1.0960, atr=0.001, stop_close=1.0960, stop_bar="2026-12-17 10:00")
    # the same HTF bar again (later M1 bars), even with a low close value passed in: not re-checked
    assert g.on_closed_bar(high=1.0990, close=1.0900, atr=0.001, stop_close=1.0940, stop_bar="2026-12-17 10:00") is None
    assert g.last_stop_bar == "2026-12-17 10:00"
    # the next HTF bar closes below the low: now it stops
    assert g.on_closed_bar(high=1.0990, close=1.0900, atr=0.001, stop_close=1.0940,
                           stop_bar="2026-12-17 10:05") == "SL"


def test_a_wick_below_the_htf_low_with_a_close_above_does_not_stop():
    g = group()
    # the M1 low is below the HTF low, but the HTF candle closes above it: no stop
    assert g.on_closed_bar(high=1.0990, close=1.0970, atr=0.001, stop_close=1.0970, stop_bar="2026-12-17 10:00") is None


def test_legacy_group_without_htf_keeps_the_m1_close_rule():
    g = group(htf=None)
    assert g.on_closed_bar(high=1.0990, close=1.0940, atr=0.001) == "SL"


def test_htf_state_survives_save_and_load():
    g = group()
    g.on_closed_bar(high=1.0990, close=1.0960, atr=0.001, stop_close=1.0960, stop_bar="2026-12-17 10:00")
    back = PositionGroup.from_dict(g.to_dict())
    assert back.htf == "M5"
    assert back.last_stop_bar == "2026-12-17 10:00"
    assert back.on_closed_bar(high=1.0990, close=1.0900, atr=0.001, stop_close=1.0940,
                              stop_bar="2026-12-17 10:00") is None
