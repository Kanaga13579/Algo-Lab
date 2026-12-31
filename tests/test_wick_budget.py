"""Wick-sweep budget (owner): a wick sweep has no HTF OCL. Its LTF pool is the conservative budget of the previous
HTF OCL ("HTF OCL -1"). Refused when that OCL did not draw at the conservative stage."""
import pytest

from algolab.framework.strategies.ladder import tree as T


def _by_event(decisions, name, key):
    return next(d for d in decisions if d.event[0] == name and d.event[1] == key)


def test_wick_draws_from_the_previous_htf_ocl_conservative_budget():
    events = [("htf_ocl", "h1", 1),          # aggressive draw from the MTF pool
              ("mtf_cons_touch", 2),         # MTF conservative touch
              ("htf_ocl", "h2", 3),          # conservative draw from the MTF pool  (HTF OCL -1 for the wick)
              ("htf_invalidated", 4),
              ("wick_htf", "w", 5),
              ("ltf_ocl", "w1", 6),
              ("ltf_agg_touch", "w1", 7)]
    out = T.plan(events, allocation_pct=2.5, aggressive_share=0.60)
    h2 = _by_event(out, "htf_ocl", "h2")
    assert h2.stage == T.CONSERVATIVE and h2.refused is None
    w1 = _by_event(out, "ltf_ocl", "w1")
    assert w1.refused is None and w1.stage == T.AGGRESSIVE
    assert w1.fraction == pytest.approx(h2.fraction * 0.60 / 3)     # aggressive slot of the wick's pool
    leaf = _by_event(out, "ltf_agg_touch", "w1")
    assert leaf.refused is None and leaf.fraction == pytest.approx(w1.fraction * 0.60)


def test_wick_is_refused_when_the_previous_htf_ocl_drew_aggressive():
    events = [("htf_ocl", "h1", 1), ("htf_invalidated", 2),
              ("wick_htf", "w", 3), ("ltf_ocl", "w1", 4)]
    out = T.plan(events, allocation_pct=2.5, aggressive_share=0.60)
    assert next(d for d in out if d.event[0] == "wick_htf").refused == "no_htf_ocl_minus_1_conservative"
    assert _by_event(out, "ltf_ocl", "w1").refused == "no_open_htf_ocl"


def test_wick_is_refused_with_no_previous_htf_ocl():
    out = T.plan([("wick_htf", "w", 1), ("ltf_ocl", "w1", 2)], allocation_pct=2.5, aggressive_share=0.60)
    assert next(d for d in out if d.event[0] == "wick_htf").refused == "no_htf_ocl_minus_1_conservative"
    assert _by_event(out, "ltf_ocl", "w1").refused == "no_open_htf_ocl"


def test_a_new_htf_ocl_replaces_the_minus_one_reference():
    # The wick looks at the most recent HTF OCL. Here that is h2, which drew aggressive, so the wick is refused.
    events = [("mtf_cons_touch", 0), ("htf_ocl", "h1", 1), ("htf_invalidated", 2),
              ("htf_ocl", "h2", 3), ("htf_invalidated", 4), ("wick_htf", "w", 5)]
    out = T.plan(events, allocation_pct=2.5, aggressive_share=0.60)
    assert next(d for d in out if d.event[0] == "wick_htf").refused == "no_htf_ocl_minus_1_conservative"
