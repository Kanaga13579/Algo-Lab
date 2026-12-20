"""SELL mirror (plan rev 2, Step 2): side-aware stop formulas and the position group (guard tests: Step 3).

The group test is the mirror property: a SELL group fed the reflected prices (p -> K - p, with each bar's high and
low swapped) must produce the same events, and its stops and trail must be the reflection of the BUY ones.
Exact when the costs are in pips (no percent of price), which is what the test uses.
"""
from __future__ import annotations

import random

import pytest

from algolab.framework import order_guard as G
from algolab.framework.protect import Protection
from algolab.framework.strategies.ladder.group import PositionGroup
from algolab.framework.strategies.seq import stops as S

K = 2.2          # reflection constant: prices stay positive, and K - level > 0 for every level used
PIP = 0.0001


# ---- side-aware stop formulas ----------------------------------------------------------------------------

def test_buy_stop_levels_unchanged():
    assert S.stop_levels_side("BUY", 1.2, 0.001, 0.5, 1.0) == S.stop_levels(1.2, 0.001, 0.5, 1.0)
    assert S.sizing_stop_side("BUY", 1.2, 1.19, 0.001, 1.0, 0.05) == S.sizing_stop(1.2, 1.19, 0.001, 1.0, 0.05)
    assert S.broker_stop_side("BUY", 1.2, 1.19, 0.05) == S.broker_stop(1.2, 1.19, 0.05)


def test_sell_stop_levels_go_above_the_htf_high():
    sl, broker = S.stop_levels_side("SELL", 1.2, 0.001, 0.5, 1.0)
    assert sl == pytest.approx(1.2005) and broker == pytest.approx(1.2015)
    assert broker > sl > 1.2
    assert S.sizing_stop_side("SELL", 1.19, 1.2, 0.001, 1.0, 0.05) == pytest.approx(max(0.001, 0.01 + 0.05 / 100 * 1.19))
    assert S.broker_stop_side("SELL", 1.19, 1.2, 0.05) == pytest.approx(1.2 + 0.05 / 100 * 1.19)


# ---- position group: the mirror property ------------------------------------------------------------------

def _protection():
    return Protection(atr_trail_enabled=True, atr_multiplier=2.0, breakeven_rr=1.0, round_trip_cost_pips=2.5)


def _group(side: str, level: float, price: float, lots: float = 1.0) -> PositionGroup:
    g = PositionGroup(group_id="g", symbol="EURUSD", htf_low=level, protection=_protection(), target_rr=None,
                      pip=PIP, side=side)
    g.add_fill(1, lots, price, stop=None)
    return g


def _random_path(seed: int, n: int = 60):
    rng = random.Random(seed)
    base, bars = 1.1, []
    for _ in range(n):
        o = base
        base += rng.uniform(-0.0015, 0.0015)
        hi = max(o, base) + rng.uniform(0, 0.0008)
        lo = min(o, base) - rng.uniform(0, 0.0008)
        bars.append((hi, lo, base, 0.0009))
    return bars


@pytest.mark.parametrize("seed", range(40))
def test_sell_group_is_the_reflection_of_the_buy_group(seed):
    entry, level = 1.1000, 1.0950            # BUY: entry above the HTF low; mirrored: K - level is the HTF high
    buy = _group("BUY", level, entry)
    sell = _group("SELL", K - level, K - entry)
    for hi, lo, cl, atr in _random_path(seed):
        rb = buy.intrabar_exit(high=hi, low=lo) or buy.on_closed_bar(high=hi, close=cl, atr=atr, low=lo)
        rs = sell.intrabar_exit(high=K - lo, low=K - hi) or \
            sell.on_closed_bar(high=K - lo, close=K - cl, atr=atr, low=K - hi)
        assert rb == rs, (seed, rb, rs)
        if rb:
            break
        assert sell.stop == pytest.approx(K - buy.stop, abs=1e-12)
        assert (sell.trail is None) == (buy.trail is None)
        if buy.trail is not None:
            assert sell.trail == pytest.approx(K - buy.trail, abs=1e-12)
        assert sell.be_armed == buy.be_armed


def test_sell_group_needs_the_bar_low_on_closed_bars():
    g = _group("SELL", 1.2, 1.1)
    with pytest.raises(ValueError):
        g.on_closed_bar(high=1.1, close=1.09, atr=0.001)


def test_group_round_trips_side_and_old_states_load_as_buy():
    g = _group("SELL", 1.2, 1.1)
    assert PositionGroup.from_dict(g.to_dict()).side == "SELL"
    d = _group("BUY", 1.0, 1.1).to_dict()
    d.pop("side")                          # a state stored before the SELL mirror
    assert PositionGroup.from_dict(d).side == "BUY"


def test_best_close_none_marker_and_legacy_zero_load_the_same():
    g = _group("BUY", 1.0, 1.1)
    d = g.to_dict()
    d["best_close"] = 0.0                  # old state: 0.0 meant "not armed"
    assert PositionGroup.from_dict(d).best_close is None


def test_mirror_paths_cover_breakeven_trail_and_exits():
    """Guards the property test above: across the seeds, breakeven, the trail and both exit reasons must occur,
    or the reflection check would be proving very little."""
    armed = trailed = 0
    reasons = set()
    for seed in range(40):
        g = _group("BUY", 1.0950, 1.1000)
        for hi, lo, cl, atr in _random_path(seed):
            r = g.intrabar_exit(high=hi, low=lo) or g.on_closed_bar(high=hi, close=cl, atr=atr, low=lo)
            if r:
                reasons.add(r)
                break
            armed += int(g.be_armed)
            trailed += int(g.trail is not None)
    assert armed > 0 and trailed > 0
    assert {"SL", "TRAIL"} <= reasons, reasons


# ---- main's HTF stop rule (owner 2026-12-17), mirrored: a group on an HTF timeframe stops only on a CLOSED HTF candle ----

def _htf_group(side: str, level: float, price: float) -> PositionGroup:
    g = _group(side, level, price)
    g.htf = "H1"
    return g


def test_sell_htf_group_stops_only_on_a_closed_htf_candle_above_the_stop():
    g = _htf_group("SELL", 1.2000, 1.1000)
    # a wick through the stop on the LTF bar does not stop the group (no new HTF bar, no stop_bar)
    assert g.on_closed_bar(high=1.2100, close=1.1000, atr=0.001, low=1.0990) is None
    # a newly CLOSED HTF candle that closes BELOW the stop does not stop it either
    assert g.on_closed_bar(high=1.1000, close=1.1000, atr=0.001, low=1.0990,
                           stop_close=1.1990, stop_bar="2026-01-01T10:00") is None
    # a newly CLOSED HTF candle that closes ABOVE the stop stops the group
    assert g.on_closed_bar(high=1.1000, close=1.1000, atr=0.001, low=1.0990,
                           stop_close=1.2010, stop_bar="2026-01-01T11:00") == "SL"


def test_buy_htf_group_mirror_of_the_same_rule():
    g = _htf_group("BUY", 1.0000, 1.1000)
    assert g.on_closed_bar(high=1.1000, close=0.9000, atr=0.001) is None          # LTF close below: ignored
    assert g.on_closed_bar(high=1.1000, close=1.1000, atr=0.001,
                           stop_close=0.9990, stop_bar="2026-01-01T10:00") == "SL"  # closed HTF below the stop


def test_sell_htf_group_requires_low_even_on_the_htf_path():
    g = _htf_group("SELL", 1.2000, 1.1000)
    with pytest.raises(ValueError):
        g.on_closed_bar(high=1.1, close=1.1, atr=0.001)
