"""The stop of a position group is the HTF low, invalidated only when an HTF candle CLOSES below it (owner rule,
2026-12-17). A closed LTF bar, or a wick, must not stop the group. Groups saved before the rule keep the old check."""
import pytest

from algolab.framework.protect import Protection
from algolab.framework.strategies.ladder.group import EXIT_FIXED_RR, PositionGroup, Child


def _group(htf="H1", htf_low=1.0, price=1.1):
    g = PositionGroup(group_id="g", symbol="EURUSD", htf_low=htf_low, protection=Protection(), target_rr=2.0,
                      exit_mode=EXIT_FIXED_RR, children=[Child(ticket=1, lots=0.1, price=price)], htf=htf)
    return g


def test_m1_close_below_the_htf_low_does_not_stop_the_group():
    g = _group()
    assert g.on_closed_bar(high=1.0, close=0.99, atr=0.001) is None      # the old rule would have exited here
    assert not g.closed and g.open_lots > 0


def test_htf_close_below_the_htf_low_stops_the_group():
    g = _group()
    reason = g.on_closed_bar(high=1.0, close=0.99, atr=0.001, stop_close=0.998, stop_bar="2026-12-17 10:00:00")
    assert reason == "SL" and g.closed


def test_a_wick_below_the_htf_low_with_an_htf_close_above_does_not_stop_it():
    g = _group()
    assert g.on_closed_bar(high=1.0, close=0.99, atr=0.001, stop_close=1.002, stop_bar="2026-12-17 11:00:00") is None
    assert not g.closed


def test_each_htf_bar_is_checked_once():
    g = _group()
    assert g.on_closed_bar(high=1.0, close=1.0, atr=0.001, stop_close=1.002, stop_bar="B1") is None
    # same bar again (no new HTF close): must not re-test
    assert g.on_closed_bar(high=1.0, close=1.0, atr=0.001, stop_close=0.5, stop_bar="B1") is None
    assert g.last_stop_bar == "B1"


def test_no_new_htf_bar_means_no_stop_check():
    g = _group()
    assert g.on_closed_bar(high=1.0, close=0.5, atr=0.001, stop_close=None, stop_bar=None) is None


def test_legacy_group_without_htf_keeps_the_old_m1_close_rule():
    g = _group(htf=None)
    assert g.on_closed_bar(high=1.0, close=0.99, atr=0.001) == "SL"


def test_htf_setting_survives_a_save_and_restore():
    g = _group()
    g.last_stop_bar = "B7"
    back = PositionGroup.from_dict(g.to_dict())
    assert back.htf == "H1" and back.last_stop_bar == "B7"
    legacy = PositionGroup.from_dict({k: v for k, v in g.to_dict().items() if k not in ("htf", "last_stop_bar")})
    assert legacy.htf is None and legacy.last_stop_bar is None
