"""Wick-sweep budget (owner): a wick sweep has no HTF OCL. Its LTF pool is the conservative budget of the previous
HTF OCL ("HTF OCL -1"). Refused when that OCL did not draw at the conservative stage."""
import pytest

from algolab.framework.strategies.ladder import tree as T


def _by_event(decisions, name, key):
    return next(d for d in decisions if d.event[0] == name and d.event[1] == key)


def test_wick_draws_from_the_first_aggressive_htf_ocl_conservative_level_budget():
    events = [("htf_ocl", "h1", 1),          # first aggressive HTF OCL ("HTF OCL -1")
              ("mtf_cons_touch", 2),
              ("htf_ocl", "h2", 3),          # conservative HTF OCL (not the reference)
              ("htf_invalidated", 4),
              ("wick_htf", "w", 5),
              ("ltf_ocl", "w1", 6),
              ("ltf_agg_touch", "w1", 7)]
    out = T.plan(events, allocation_pct=2.5, aggressive_share=0.60)
    h1 = _by_event(out, "htf_ocl", "h1")
    assert h1.stage == T.AGGRESSIVE and h1.refused is None
    w1 = _by_event(out, "ltf_ocl", "w1")
    assert w1.refused is None and w1.stage == T.AGGRESSIVE
    # wick pool parent = h1 drawn budget x (1 - share); its aggressive slot = parent x share / 3
    assert w1.fraction == pytest.approx(h1.fraction * 0.40 * 0.60 / 3)
    leaf = _by_event(out, "ltf_agg_touch", "w1")
    assert leaf.refused is None and leaf.fraction == pytest.approx(w1.fraction * 0.60)


def test_wick_is_refused_when_the_cycle_has_no_aggressive_htf_ocl():
    out = T.plan([("wick_htf", "w", 1), ("ltf_ocl", "w1", 2)], allocation_pct=2.5, aggressive_share=0.60)
    assert next(d for d in out if d.event[0] == "wick_htf").refused == "no_htf_ocl_minus_1_conservative"
    assert _by_event(out, "ltf_ocl", "w1").refused == "no_open_htf_ocl"


def test_first_aggressive_is_the_reference_not_the_latest_htf_ocl():
    # The reference is the FIRST aggressive HTF OCL (h1), even when a later HTF OCL (h2) exists.
    events = [("htf_ocl", "h1", 1), ("htf_invalidated", 2), ("htf_ocl", "h2", 3), ("htf_invalidated", 4),
              ("wick_htf", "w", 5), ("ltf_ocl", "w1", 6)]
    out = T.plan(events, allocation_pct=2.5, aggressive_share=0.60)
    h1 = _by_event(out, "htf_ocl", "h1")
    assert _by_event(out, "ltf_ocl", "w1").fraction == pytest.approx(h1.fraction * 0.40 * 0.60 / 3)
