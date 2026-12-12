"""Owner rule (2026-12-12), budget split:
- MTF level: 3 aggressive OCLs, then 2 conservative OCLs. Aggressive slots not filled at the conservative touch move to
  the FIRST conservative OCL. Every conservative OCL has the same conservative slot.
- HTF level (an LTF OCL's budget): 1 aggressive OCL, then the conservative level (1 slot).
- LTF entries: 1 aggressive entry, then the conservative entry. An aggressive share not used moves to the conservative.
- The aggressive / conservative ratio is an input (validated, owner bounds 50-80 %) and applies at every level.
- The parts add up to the parent exactly."""
import pytest

from algolab.framework.strategies.ladder import tree as T

P = 2.5
SHARE = 0.60
MTF_AGG = P / 100 * SHARE / 3          # 0.5 % of equity
MTF_CONS = P / 100 * (1 - SHARE) / 2   # 0.5 % of equity


def _mtf(events, share=SHARE):
    return [d for d in T.plan(events, P, share) if d.level == "mtf" and d.refused is None]


def test_three_aggressive_ocls_then_two_conservative_at_the_mtf_level():
    fracs = [d.fraction for d in T.plan(
        [("htf_ocl", "A", "M", 1), ("htf_ocl", "B", "M", 2), ("htf_ocl", "C", "M", 3),
         ("mtf_cons_touch", "M", 4), ("htf_ocl", "D", "M", 5), ("htf_ocl", "E", "M", 6),
         ("htf_ocl", "F", "M", 7)], P, SHARE) if d.level == "mtf" and d.event[0] == "htf_ocl"]
    assert fracs[:3] == [pytest.approx(MTF_AGG)] * 3        # the three aggressive OCLs
    assert fracs[3] == pytest.approx(MTF_CONS)               # first conservative: no unused aggressive
    assert fracs[4] == pytest.approx(MTF_CONS)               # second conservative: same slot
    assert fracs[5] is None or fracs[5] == 0.0               # a third conservative is refused


def test_unused_aggressive_slots_move_to_the_first_conservative_ocl():
    out = T.plan([("htf_ocl", "A", "M", 1), ("mtf_cons_touch", "M", 2),
                  ("htf_ocl", "B", "M", 3), ("htf_ocl", "C", "M", 4)], P, SHARE)
    b = next(d for d in out if d.event[1] == "B")
    c = next(d for d in out if d.event[1] == "C")
    assert b.fraction == pytest.approx(MTF_CONS + 2 * MTF_AGG)     # 2 aggressive slots never filled
    assert c.fraction == pytest.approx(MTF_CONS)                   # the second conservative: its own slot only


def test_no_touch_means_no_conservative_draw_and_the_aggressive_stays_waiting():
    out = T.plan([("htf_ocl", "A", "M", 1), ("htf_ocl", "B", "M", 2), ("htf_ocl", "C", "M", 3),
                  ("htf_ocl", "D", "M", 4)], P, SHARE)
    d = next(x for x in out if x.event[1] == "D")
    assert d.refused == "mtf_slots_used_or_not_armed"
    assert not any(x.stage == T.CONSERVATIVE for x in out)


def _live(out, name):
    return next(d for d in out if d.event[0] == "ltf_agg_touch" and d.event[1] == name)


def test_htf_level_three_aggressive_then_two_conservative_ltf_ocls():
    # HTF OCL "A" drew one MTF aggressive slot (MTF_AGG); its LTF OCLs split that budget 3 aggressive + 2 conservative.
    # LTF OCLs draw their HTF slot when they go live (their aggressive touch). Two go live aggressive before the
    # conservative touch, so one aggressive slot is unused and moves to the first conservative OCL.
    out = T.plan([("htf_ocl", "A", "M", 1),
                  ("ltf_ocl", "x", "A", 2), ("ltf_agg_touch", "x", 3),
                  ("ltf_ocl", "y", "A", 4), ("ltf_agg_touch", "y", 5),
                  ("htf_cons_touch", "A", 6),
                  ("ltf_ocl", "z", "A", 7), ("ltf_agg_touch", "z", 8),
                  ("ltf_ocl", "v", "A", 9), ("ltf_agg_touch", "v", 10),
                  ("ltf_ocl", "u", "A", 11), ("ltf_agg_touch", "u", 12)], P, SHARE)
    htf_budget = MTF_AGG
    agg = htf_budget * SHARE / 3
    cons = htf_budget * (1 - SHARE) / 2
    for name in ("x", "y"):
        assert _live(out, name).context[1][0] == T.AGGRESSIVE
        assert _live(out, name).context[1][2] == pytest.approx(agg)
    assert _live(out, "z").context[1][0] == T.CONSERVATIVE
    assert _live(out, "z").context[1][2] == pytest.approx(cons + agg)   # first conservative: slot + 1 unused aggressive
    assert _live(out, "v").context[1][2] == pytest.approx(cons)         # second conservative: its own slot
    assert _live(out, "u").refused == "htf_slots_used_or_not_armed"     # a third conservative is refused


def test_htf_level_refuses_a_fourth_aggressive_ltf_ocl():
    out = T.plan([("htf_ocl", "A", "M", 1),
                  ("ltf_ocl", "x", "A", 2), ("ltf_agg_touch", "x", 3),
                  ("ltf_ocl", "y", "A", 4), ("ltf_agg_touch", "y", 5),
                  ("ltf_ocl", "w", "A", 6), ("ltf_agg_touch", "w", 7),
                  ("ltf_ocl", "q", "A", 8), ("ltf_agg_touch", "q", 9)], P, SHARE)
    assert out[-1].refused == "htf_slots_used_or_not_armed"


def test_a_pattern_killed_before_its_touch_uses_no_htf_slot():
    # Option B (owner, 2026-12-12): L1 forms and is killed; L2 forms, touches and goes live. L2 gets the first slot.
    out = T.plan([("htf_ocl", "A", "M", 1),
                  ("ltf_ocl", "L1", "A", 2), ("ltf_invalidated", "L1", 3),
                  ("ltf_ocl", "L2", "A", 4), ("ltf_agg_touch", "L2", 5)], P, SHARE)
    live = _live(out, "L2")
    assert live.refused is None and live.context[1][1] == 1           # slot 1, not slot 2


def test_ltf_entries_one_aggressive_then_conservative_and_unused_share_moves():
    out = T.plan([("htf_ocl", "A", "M", 1), ("ltf_ocl", "x", "A", 2), ("ltf_agg_touch", "x", 3),
                  ("ltf_cons_touch", "x", 4)], P, SHARE)
    agg = next(d for d in out if d.stage == "leaf_aggressive")
    cons = next(d for d in out if d.stage == "leaf_conservative")
    budget = _live(out, "x").context[1][2]                             # the HTF slot the LTF OCL drew at going live
    assert agg.fraction == pytest.approx(budget * SHARE)
    assert cons.fraction == pytest.approx(budget * (1 - SHARE))


@pytest.mark.parametrize("share", [0.5, 0.6, 0.8])
def test_the_ratio_is_an_input_and_the_parts_add_up_to_the_parent(share):
    out = _mtf([("htf_ocl", "A", "M", 1), ("htf_ocl", "B", "M", 2), ("htf_ocl", "C", "M", 3),
                ("mtf_cons_touch", "M", 4), ("htf_ocl", "D", "M", 5), ("htf_ocl", "E", "M", 6)], share)
    total = sum(d.fraction for d in out)
    assert total == pytest.approx(P / 100)                          # all parts, nothing created


def test_ratio_outside_the_owner_bounds_is_refused_not_clamped():
    with pytest.raises(ValueError):
        T.tree_budgets(P, 0.95)
    with pytest.raises(ValueError):
        T.tree_budgets(P, 0.2)


def test_touch_with_no_aggressive_ocl_draws_exactly_the_allocation_over_the_two_conservative_ocls():
    out = T.plan([("mtf_cons_touch", "M", 1), ("htf_ocl", "A", "M", 2), ("htf_ocl", "B", "M", 3),
                  ("htf_ocl", "C", "M", 4)], P, SHARE)
    drawn = [d.fraction for d in out if d.event[0] == "htf_ocl" and d.refused is None]
    assert len(drawn) == 2                              # the two conservative OCLs; the third is refused
    assert sum(drawn) == pytest.approx(P / 100)         # the whole allocation, pooled to conservative
