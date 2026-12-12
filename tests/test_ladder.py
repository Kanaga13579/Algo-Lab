"""Risk ladder / tree (plan 6.5), ported from Algo-Pro risk_tree.py and risk_ladder.py at 32442ef.

Numbers are the plan's: symbol allocation min(2.5 %, 8 % / n); at A = 2.5 %: HTF 0.50 %, LTF 0.10 %, leaves 0.06 % / 0.04 % (60/40).
Budget pool (owner decisions 2026-12-11): unused aggressive budget passes to the conservative stage of the same level.
Ceiling: 0.5 % of equity planned loss at the HTF stop per HTF cycle. Order cap: min(0.4 % equity, buffer room)."""
import pytest

from algolab.framework.strategies.ladder import book as B
from algolab.framework.strategies.ladder import tree as T

AGG, CONS = T.AGGRESSIVE, T.CONSERVATIVE
EURUSD = B.LotSpec(contract_size=100_000, lot_step=0.01, min_lot=0.01, max_lots=50.0, rate=1.0)


# ---- allocation and budgets: the plan's numbers ----

@pytest.mark.parametrize("n,expected", [(1, 2.5), (3, 2.5), (4, 2.0), (5, 1.6), (6, 1.33), (7, 1.14),
                                        (8, 1.0), (9, 0.89)])
def test_symbol_allocation_table(n, expected):
    assert T.symbol_allocation_pct(n) == pytest.approx(expected, abs=0.005)


def test_budgets_at_two_and_a_half_percent_match_the_plan():
    t = T.tree_budgets(2.5)
    assert t.htf_slot[AGG] == pytest.approx(0.0050)               # HTF 0.50 %
    assert t.ltf_slot[(AGG, AGG)] == pytest.approx(0.0010)        # LTF 0.10 %
    assert t.entry[(AGG, AGG, AGG)] == pytest.approx(0.00020)     # UNUSED TABLE: planner leaves are LTF draw x share


def test_budgets_are_0_2_0_04_0_008_of_the_allocation():
    a = 0.04
    t = T.tree_budgets(4.0)
    assert t.htf_slot[AGG] == pytest.approx(0.20 * a) and t.htf_slot[CONS] == pytest.approx(0.20 * a)
    assert t.ltf_slot[(AGG, AGG)] == pytest.approx(0.04 * a)
    assert t.entry[(AGG, AGG, AGG)] == pytest.approx(0.008 * a)  # UNUSED TABLE (tree_budgets().entry is not read by plan())


# ---- slot sums: every level adds back to its parent budget ----

def test_mtf_slots_sum_to_the_allocation():
    t = T.tree_budgets(2.5)
    total = 3 * t.htf_slot[AGG] + 2 * t.htf_slot[CONS]
    assert total == pytest.approx(t.allocation)


def test_htf_and_ltf_slots_sum_to_their_parents_at_every_stage():
    t = T.tree_budgets(2.5)
    for h in (AGG, CONS):
        parent = t.htf_slot[h]
        ltf_total = 3 * t.ltf_slot[(h, AGG)] + 2 * t.ltf_slot[(h, CONS)]
        assert ltf_total == pytest.approx(parent)
        for l in (AGG, CONS):
            # UNUSED TABLE: tree_budgets().entry is not read by plan(); kept for display only
            entry_total = 3 * t.entry[(h, l, AGG)] + 2 * t.entry[(h, l, CONS)]
            assert entry_total == pytest.approx(t.ltf_slot[(h, l)])


def test_leaf_split_is_60_40_within_each_ltf_budget():
    t = T.tree_budgets(2.5)
    budget = t.ltf_slot[(AGG, AGG)]
    assert T.stage_slot(budget, AGG, 0.60) * 3 == pytest.approx(budget * 0.60)
    assert T.stage_slot(budget, CONS, 0.60) * 2 == pytest.approx(budget * 0.40)


def test_aggressive_share_outside_the_owner_bounds_is_refused_not_clamped():
    with pytest.raises(ValueError):
        T.tree_budgets(2.5, aggressive_share=0.9)


# ---- gates: 3 aggressive slots, wait for the conservative touch, 2 conservative slots ----

def test_mtf_level_waits_then_the_pool_draws_conservative_until_empty():
    # 2.5 % level, share 0.60: 3 aggressive draws of 0.50 %, pool left 1.00 %, conservative draw 0.50 %.
    ev = [("htf_ocl", "a"), ("htf_ocl", "b"), ("htf_ocl", "c"), ("htf_ocl", "d"),   # 4th refused: waiting
          ("mtf_cons_touch",), ("htf_ocl", "e"), ("htf_ocl", "f"), ("htf_ocl", "g")]
    out = T.plan(ev, 2.5)
    stages = [d.stage for d in out if d.event[0] == "htf_ocl"]
    assert stages[:3] == [AGG, AGG, AGG] and stages[3] is None
    assert stages[4] == CONS and out[4 + 1].fraction == pytest.approx(0.0050)   # e draws 0.50 %
    assert stages[5] == CONS                                                    # f draws the second 0.50 %
    assert stages[6] is None and out[7].refused == "mtf_slots_used_or_not_armed"  # pool empty


def test_untouched_conservative_key_refuses_the_slot():
    out = T.plan([("htf_ocl", "a"), ("htf_ocl", "b"), ("htf_ocl", "c"), ("htf_ocl", "d")], 2.5)
    assert out[3].stage is None and out[3].refused == "mtf_slots_used_or_not_armed"


def test_each_leaf_touch_is_used_once():
    ev = [("mtf_cons_touch",), ("htf_ocl", "h"), ("htf_cons_touch",), ("ltf_ocl", "l"),
          ("ltf_agg_touch", "l"), ("ltf_agg_touch", "l")]
    out = T.plan(ev, 2.5)
    assert out[4].stage == "leaf_aggressive" and out[5].refused == "already_used"


# ---- book: order cap, ceiling, carry ----

def test_order_is_capped_at_forty_basis_points_of_equity():
    # HTF aggressive budget at 2.5 % is 0.50 %; the order cap of 0.40 % trims it.
    book = B.LadderBook(equity=10_000, htf_low=1.0950, loss_ceiling=0.005, per_order_cap=0.004)
    order, why = book.place("h1", 1.1000, fraction=0.0050, sizing_stop=0.0050, spec=EURUSD, buffer_room=0.01)
    assert why is None
    # 40 USD / (0.0050 x 100 000) = 0.08 lot. The slot would be 0.10 lot; the 0.02 lot above the cap is carried.
    assert order.lots == pytest.approx(0.08)
    assert book.carry == pytest.approx(0.02)


def test_buffer_room_below_the_cap_limits_the_order():
    book = B.LadderBook(equity=10_000, htf_low=1.0950, loss_ceiling=0.005, per_order_cap=0.004)
    order, _ = book.place("h1", 1.1000, fraction=0.0050, sizing_stop=0.0050, spec=EURUSD, buffer_room=0.001)
    assert order.lots == pytest.approx(0.02)                          # 10 USD / 500 per lot
    assert book.carry == pytest.approx(0.08)                          # 0.10 slot - 0.02 child goes to the next OCL


def test_missing_buffer_room_refuses_the_order_fail_closed():
    book = B.LadderBook(equity=10_000, htf_low=1.0950)
    order, why = book.place("h1", 1.1000, fraction=0.0020, sizing_stop=0.0050, spec=EURUSD)
    assert order is None and why == "no_buffer_room"


def test_ceiling_is_never_exceeded_across_many_orders():
    book = B.LadderBook(equity=10_000, htf_low=1.0950, loss_ceiling=0.005, per_order_cap=0.004)
    for i in range(20):
        book.place(f"o{i}", 1.1000, fraction=0.0040, sizing_stop=0.0050, spec=EURUSD, buffer_room=0.01)
    assert book.htf_planned_risk() <= 0.005 * 10_000 + 1e-9


def test_second_order_in_the_same_htf_cycle_is_refused_by_the_ceiling():
    book = B.LadderBook(equity=10_000, htf_low=1.0950, loss_ceiling=0.005, per_order_cap=0.004)
    first, _ = book.place("h1", 1.1000, fraction=0.0040, sizing_stop=0.0050, spec=EURUSD, buffer_room=0.01)
    second, why = book.place("h2", 1.1000, fraction=0.0040, sizing_stop=0.0050, spec=EURUSD, buffer_room=0.01)
    assert first is not None and second is None and why == "loss_ceiling"


def test_new_htf_cycle_resets_the_ceiling_but_not_the_carry():
    book = B.LadderBook(equity=10_000, htf_low=1.0950, loss_ceiling=0.010, per_order_cap=0.004)
    first, _ = book.place("h1", 1.1000, fraction=0.0040, sizing_stop=0.0050, spec=EURUSD, buffer_room=0.01)
    book.record_fill(first, 0.03)
    book.invalidate("h1")                                              # 0.05 lot unfilled, carried
    book.new_htf_cycle()
    second, why = book.place("h2", 1.1000, fraction=0.0040, sizing_stop=0.0050, spec=EURUSD, buffer_room=0.01)
    assert why is None and second.carry == pytest.approx(0.05)
    assert second.lots == pytest.approx(0.08)                          # the cap clamps the child, carry is 0.13
    assert book.carry == pytest.approx(0.05)                           # 0.05 still waiting in the pool


def test_carry_crosses_two_htf_ocls_in_the_same_mtf_cycle():
    book = B.LadderBook(equity=10_000, htf_low=1.0950, loss_ceiling=0.005, per_order_cap=0.004)
    a, _ = book.place("h1", 1.1000, fraction=0.0010, sizing_stop=0.0050, spec=EURUSD, buffer_room=0.01)
    assert a.lots == pytest.approx(0.02)                               # 10 USD / 500 per lot
    book.invalidate("h1")                                              # 0.02 lot carried into the next HTF OCL
    book.new_htf_cycle()
    b, _ = book.place("h2", 1.1000, fraction=0.0010, sizing_stop=0.0050, spec=EURUSD, buffer_room=0.01)
    assert b.carry == pytest.approx(0.02) and b.lots == pytest.approx(0.04)   # under the cap, all placed
    book.invalidate("h2")                                              # unfilled 0.04 carried again
    book.new_htf_cycle()
    c, _ = book.place("h3", 1.1000, fraction=0.0010, sizing_stop=0.0050, spec=EURUSD, buffer_room=0.01)
    assert c.carry == pytest.approx(0.04) and c.lots == pytest.approx(0.06)


def test_refused_order_keeps_the_carry_in_the_pool():
    book = B.LadderBook(equity=10_000, htf_low=1.0950, loss_ceiling=0.005, per_order_cap=0.004)
    first, _ = book.place("h1", 1.1000, fraction=0.0040, sizing_stop=0.0050, spec=EURUSD, buffer_room=0.01)
    book.record_fill(first, 0.0)
    book.invalidate("h1")                                              # 0.08 lot carried
    refused, why = book.place("h2", 1.1000, fraction=0.0040, sizing_stop=0.0050, spec=EURUSD, buffer_room=0.01)
    assert refused is None and why == "loss_ceiling"
    assert book.carry == pytest.approx(0.08)                           # still in the pool


def test_price_at_or_below_htf_low_is_refused():
    book = B.LadderBook(equity=10_000, htf_low=1.0950)
    order, why = book.place("h1", 1.0950, fraction=0.0010, sizing_stop=0.0050, spec=EURUSD, buffer_room=0.01)
    assert order is None and why == "price_at_or_below_htf_low"


def test_no_sizing_stop_is_refused_fail_closed():
    book = B.LadderBook(equity=10_000, htf_low=1.0950)
    order, why = book.place("h1", 1.1000, fraction=0.0010, sizing_stop=None, spec=EURUSD, buffer_room=0.01)
    assert order is None and why == "invalid sizing inputs"


def test_cap_clamps_the_child_and_the_blocked_lots_go_to_the_next_ocl():
    # Algo-Pro rules 11.9 #26: a per-order cap clamps each child; blocked shares carry, they are not dropped.
    book = B.LadderBook(equity=10_000, htf_low=1.0950, loss_ceiling=0.02, per_order_cap=0.004)
    a, _ = book.place("o1", 1.1000, fraction=0.0050, sizing_stop=0.0050, spec=EURUSD, buffer_room=0.01)
    assert a.lots == pytest.approx(0.08) and book.carry == pytest.approx(0.02)
    b, _ = book.place("o2", 1.1000, fraction=0.0050, sizing_stop=0.0050, spec=EURUSD, buffer_room=0.01)
    assert b.carry == pytest.approx(0.02) and b.lots == pytest.approx(0.08)    # 0.10 + 0.02 clamped to 0.08
    assert book.carry == pytest.approx(0.04)


def test_blocked_lots_are_never_counted_as_planned_risk():
    book = B.LadderBook(equity=10_000, htf_low=1.0950, loss_ceiling=0.02, per_order_cap=0.004)
    book.place("o1", 1.1000, fraction=0.0050, sizing_stop=0.0050, spec=EURUSD, buffer_room=0.01)
    assert book.htf_planned_risk() == pytest.approx(40.0)              # only the 0.08 child, not the 0.10 slot


# ---- personal buffer room (owner confirmed 2026-12-05): portfolio cap minus open planned risk ----

def test_personal_buffer_room_is_the_portfolio_cap_minus_open_planned_risk():
    # equity 10 000, portfolio cap 8 % = 800 USD, open planned risk 790 USD -> room 10 USD = 0.10 %
    assert B.personal_buffer_room(10_000, 790.0, 8.0) == pytest.approx(0.0010)


def test_personal_buffer_room_is_zero_when_the_cap_is_used_up():
    assert B.personal_buffer_room(10_000, 900.0, 8.0) == 0.0


def test_personal_buffer_room_with_nothing_open_is_the_whole_cap():
    assert B.personal_buffer_room(10_000, 0.0, 8.0) == pytest.approx(0.08)


def test_personal_buffer_room_fails_closed_on_bad_inputs():
    assert B.personal_buffer_room(0, 0.0, 8.0) == 0.0
    assert B.personal_buffer_room(10_000, 0.0, 0.0) == 0.0


# ---- budget pool (owner decisions 2026-12-11): pass-down within a level, forfeit at invalidation ----
# Budgets are fractions of equity at 2.5 %, share 0.60: an HTF OCL is 0.50 %, an LTF OCL draws 0.10 %.
# Aggressive draw = parent x 0.60 / 3 = 0.10 % (LTF). Conservative draw = parent x 0.40 / 2 = 0.10 % (LTF).

def _ltf_fracs(out):
    return [d.fraction for d in out if d.event[0] == "ltf_ocl" and d.refused is None]


def test_case4_a_second_touch_at_the_same_level_changes_nothing():
    base = [("htf_ocl", "H1"), ("ltf_ocl", "a"), ("htf_cons_touch",), ("ltf_ocl", "b"), ("ltf_ocl", "c")]
    once = T.plan(base, 2.5)
    twice = T.plan(base[:3] + [("htf_cons_touch",)] + base[3:], 2.5)
    assert twice[3].refused == "not_waiting" and twice[3].fraction == 0.0
    assert _ltf_fracs(twice) == _ltf_fracs(once)                        # same draws, no extra pool


def test_case6_mtf_no_touch_forfeits_the_mtf_unused_budget_and_grants_nothing_below():
    ev = [("htf_ocl", f"h{i}") for i in range(1, 6)]
    out = T.plan(ev, 2.5)
    assert sum(d.fraction for d in out if d.refused is None) == pytest.approx(0.0150)   # 1.00 % forfeited
    assert all(d.refused == "mtf_slots_used_or_not_armed" for d in out[3:])


def test_touch_before_any_ocl_pools_the_whole_aggressive_budget_to_conservative():
    # Owner rule (2026-12-12): no aggressive OCL is needed first. A touch with none formed pools the whole aggressive
    # budget, and the first conservative OCL takes it with its own conservative slot.
    out = T.plan([("mtf_cons_touch",), ("htf_cons_touch",), ("htf_ocl", "H1")], 2.5)
    assert out[0].refused is None                      # accepted at the MTF level, with nothing formed
    assert out[2].stage == CONS and out[2].refused is None
    share = T.DEFAULT_AGGRESSIVE_SHARE
    parent = 0.025 * 1.0                               # the first HTF OCL draws from the allocation
    assert out[2].fraction == pytest.approx(parent * (1 - share) / 2 + parent * share)


# ---- conservation and statelessness ----

@pytest.mark.parametrize("share", [0.50, 0.60, 0.80])
def test_pool_total_equals_the_parent_budget_when_a_touch_happens(share):
    # LTF OCLs draw the HTF pool when they go live (their aggressive touch). One aggressive, then the conservative
    # touch, then more OCLs go live: the draws add up to the HTF parent exactly, and the rest are refused.
    ev = [("htf_ocl", "H1"), ("ltf_ocl", "a"), ("ltf_agg_touch", "a", 1), ("htf_cons_touch",)]
    t = 2
    for c in "bcdefghijklmnop":
        ev += [("ltf_ocl", c), ("ltf_agg_touch", c, t)]
        t += 1
    out = T.plan(ev, 2.5, share)
    parent = T.tree_budgets(2.5, share).htf_slot[AGG]
    drawn = [d.context[1][2] for d in out if d.event[0] == "ltf_agg_touch" and d.refused is None]
    assert sum(drawn) == pytest.approx(parent)


def _random_events(rng, n):
    kinds = ["htf_ocl", "htf_cons_touch", "ltf_ocl", "ltf_agg_touch", "ltf_cons_touch",
             "htf_invalidated", "mtf_cons_touch"]
    ids = [f"o{i}" for i in range(12)]
    events = []
    for _ in range(n):
        k = rng.choice(kinds)
        if k in ("htf_cons_touch", "htf_invalidated", "mtf_cons_touch"):
            events.append((k,))
        elif k == "htf_ocl" or k == "ltf_ocl":
            events.append((k, rng.choice(ids)))
        else:
            events.append((k, rng.choice(ids)))
    return events


@pytest.mark.parametrize("seed", range(40))
def test_no_budget_is_created_per_htf_ocl_or_per_mtf_cycle(seed):
    # Random event sequences. Each HTF OCL's LTF draws must fit its own budget; the MTF draws must fit 2.5 %.
    import random
    rng = random.Random(seed)
    events = _random_events(rng, 120)
    out = T.plan(events, 2.5, rng.choice([0.50, 0.60, 0.80]))
    mtf_total = 0.0
    htf_budget = None
    htf_used = 0.0
    for d in out:
        if d.event[0] == "htf_ocl" and d.refused is None:
            mtf_total += d.fraction
            htf_budget, htf_used = d.fraction, 0.0
        elif d.event[0] == "htf_invalidated":
            htf_budget = None
        elif d.event[0] == "ltf_ocl" and d.refused is None and htf_budget is not None:
            htf_used += d.fraction
            assert htf_used <= htf_budget + 1e-12
    assert mtf_total <= 0.025 + 1e-12


def test_plan_is_stateless_for_the_same_events():
    ev = [("htf_ocl", "H1"), ("ltf_ocl", "a"), ("htf_cons_touch",), ("ltf_ocl", "b"), ("ltf_ocl", "c")]
    first = [(d.stage, d.fraction, d.refused, d.slot) for d in T.plan(ev, 2.5)]
    second = [(d.stage, d.fraction, d.refused, d.slot) for d in T.plan(ev, 2.5)]
    assert first == second


def test_refusal_reasons_keep_their_names():
    assert T.plan([("htf_cons_touch",)], 2.5)[0].refused == "no_open_htf_ocl"
    assert T.plan([("ltf_ocl", "x")], 2.5)[0].refused == "no_open_htf_ocl"
    waiting = T.plan([("htf_ocl", "a"), ("htf_ocl", "b"), ("htf_ocl", "c"), ("htf_ocl", "d")], 2.5)
    assert waiting[3].refused == "mtf_slots_used_or_not_armed"
