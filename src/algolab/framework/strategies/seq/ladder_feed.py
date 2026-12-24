"""Orders for the newest closed bar, from the cycle events and the risk ladder (plan 6.5 + 6.6 wiring).

The cycle engine replays the history on every call, so the ladder book is replayed the same way: no state is
stored between bars. Full fill is assumed for each child during the replay (as in Algo-Pro ladder_plan); live
fills are reconciled by the bot. One book serves one MTF setup: its HTF low changes with each HTF cycle, and its
carry runs across HTF cycles inside the setup.

Pure: no broker calls. Returns the orders whose touch is on the newest closed LTF bar (the only ones that can
become orders), each with its lots and sizing stop.
"""
from __future__ import annotations

from typing import Dict, List, Optional

import pandas as pd

from algolab.framework.strategies.ladder import tree as T
from algolab.framework.strategies.ladder.book import LadderBook, LotSpec, Order
from algolab.framework.strategies.seq import cycle as C
from algolab.framework.strategies.seq import funnel as F
from algolab.framework.strategies.seq.stops import sizing_stop, stop_levels, stop_levels_side
from algolab.framework.strategies.seq.sequence import side_of

TOUCH_EVENT = {"aggressive": "ltf_agg_touch", "conservative": "ltf_cons_touch"}
TIERS = ("aggressive", "conservative")


def _count_substages(tree_events: list, newest) -> None:
    """Sub-stage counts for the newest closed LTF bar, read from the cycle's timed tree events (no extra scans).
    Only called while a funnel collects. An event counts when its time is the newest bar (LTF patterns and
    touches), or when it has happened by then (the MTF conservative touch, which holds for the whole setup)."""
    cons_touched = False
    for e in tree_events:
        name, t = e[0], e[-1]
        if name == "mtf_cons_touch":
            cons_touched = cons_touched or t <= newest
        elif t == newest:
            if name == "ltf_ocl":
                F.hit("ltf_pattern_found")
                F.unique_hit("ltf_pattern_found", e[1])          # distinct LTF patterns: keyed by their id
            elif name == "ltf_agg_touch":
                F.hit("ltf_aggressive_trigger")
                F.hit("ltf_level_touched")
                F.unique_hit("ltf_aggressive_trigger", e[1])
                F.unique_hit("ltf_level_touched", e[1])
            elif name == "ltf_cons_touch":
                F.hit("ltf_level_touched")
                F.unique_hit("ltf_level_touched", e[1])
    if cons_touched:
        F.hit("mtf_conservative_touch_htf_ocl")       # reached here, so the HTF sweep is confirmed too
        for e in tree_events:
            if e[0] == "htf_ocl":
                F.unique_hit("mtf_conservative_touch_htf_ocl", e[1])


def _count_unique_events(plan: list, tree_events: list) -> None:
    """Each distinct LTF and HTF event is counted ONCE over the window, keyed by its own id (owner, 2026-12-18), so
    the numbers do not depend on how many bars the window moved. HTF OCLs are split by the MTF slot they drew from."""
    for e in tree_events:
        name = e[0]
        if name == "ltf_ocl":
            F.unique_hit("ltf_pattern_formed", e[1])               # one LTF pattern = one event
        elif name == "ltf_agg_touch":
            F.unique_hit("ltf_aggressive_touch", e[1])             # a status of the same LTF pattern
        elif name == "ltf_cons_touch":
            F.unique_hit("ltf_conservative_touch", e[1])
    for d in plan:
        if d.event[0] != "htf_ocl":
            continue
        # The same HTF OCL key as cycle.run: the MTF touch time and the HTF key time (absolute, not a window position).
        key = f"{d.event[2].split('|')[1]}|{d.event[-1]}"
        if d.refused is not None:
            F.unique_hit("htf_ocl_refused", key)
            continue
        # The HTF OCL draws its budget from the MTF level: its stage (aggressive or conservative) is on the decision.
        stage = d.stage if d.stage in (T.AGGRESSIVE, T.CONSERVATIVE) else "unassigned"
        F.unique_hit(f"htf_ocl_formed_{stage}", key)           # of which: the MTF slot it drew from


def _count_ocl_ordinals(plan: list, newest) -> None:
    """Ordinal of each LTF OCL that goes live within its HTF OCL, as the ladder numbers them: the HTF level has
    HTF_AGGRESSIVE_COUNT aggressive slots, then HTF_CONSERVATIVE_COUNT conservative slots. The slot is drawn when the
    LTF OCL goes live (its aggressive touch), so it is read from that touch's context. Counted only on the newest bar."""
    for d in plan:
        if d.event[0] != "ltf_agg_touch" or d.refused is not None or d.event[-1] != newest:
            continue
        htf = d.context[1] if len(d.context) > 1 else None
        if not htf:
            continue
        stage, slot, _ = htf
        if stage == T.AGGRESSIVE and slot <= T.HTF_AGGRESSIVE_COUNT:
            F.hit(f"htf_aggressive_ocl_{slot}")
        elif stage == T.CONSERVATIVE and slot <= T.HTF_CONSERVATIVE_COUNT:
            F.hit(f"htf_conservative_ocl_{slot}")


def attribution(d, ocl_id: str, touch: str, htf_of: dict | None = None) -> dict:
    """Which MTF level, HTF OCL and LTF OCL an order came from (plan rev 3). Read from the touch decision's context:
    (MTF (stage, slot, budget) or None, HTF (stage, slot, budget) or None, leaf stage). Labels are stable strings,
    so the attribution report can group on them: e.g. mtf "aggressive_1", htf "conservative_2", ltf "aggressive"."""
    ctx = d.context if d.context else ()
    mtf = ctx[0] if len(ctx) > 0 else None
    htf = ctx[1] if len(ctx) > 1 else None
    leaf = ctx[2] if len(ctx) > 2 else None
    tier = mtf[0] if mtf else None
    return {"mtf": f"{mtf[0]}_{mtf[1]}" if mtf else None,
            "htf": f"{htf[0]}_{htf[1]}" if htf else None,
            "ltf": "aggressive" if touch == "ltf_agg_touch" else "conservative",
            "leaf": leaf,
            "ltf_ocl": str(ocl_id),
            "htf_ocl": _stable_htf((htf_of or {}).get(str(ocl_id))),
            "tier": tier}


def _stable_htf(htf_id) -> str | None:
    """The HTF OCL's stable identity: its MTF touch time and its key time (the cycle id carries a window position)."""
    if htf_id is None:
        return None
    p = str(htf_id).split("|")
    return f"{p[1]}|{p[-1]}" if len(p) >= 4 else str(htf_id)


def _count_lifecycle(cycles) -> None:
    """Lifetime counts for the funnel, per parent (owner, 2026-12-19). A level is counted once per parent for the whole
    life of that parent, not once per bar it stays live:
      life_1_mtf_setup : each MTF setup (one touch, live until it is invalidated)
      life_2_htf_ocl   : each HTF OCL bound to an MTF setup (capacity: 3 aggressive + 2 conservative per MTF setup)
      life_3_ltf_ocl   : each LTF OCL touch (aggressive or conservative) under an HTF OCL (capacity: 3 + 2 per HTF OCL)
    Orders are counted once per order key in life_4_order_offered (see _count_lifecycle_orders)."""
    # The MTF id is "mtf|touch|end" and `end` is a position in the current window, so it changes as the window moves.
    # The lifetime key is built from the stable parts only: the touch time (MTF) and the key time (HTF). LTF ids are
    # already absolute ("<bar time>|<break>").
    for cyc in cycles:
        if cyc.mtf_id is None:
            continue
        mtf_key = str(cyc.mtf_id).split("|")[1]
        F.unique_hit("life_1_mtf_setup", mtf_key)
        if cyc.htf_id is None:
            continue
        htf_key = f"{mtf_key}|{str(cyc.htf_id).split('|')[-1]}"
        F.unique_hit("life_2_htf_ocl", htf_key)
        for e in cyc.events:
            if e[0] in ("aggressive", "conservative"):
                F.unique_hit("life_3_ltf_ocl", f"{htf_key}|{e[1]}|{e[0]}")


def _count_slot_lifetimes(plan: list, cycles) -> None:
    """Slot-level lifetime counts (owner, 2026-12-19). Each slot is counted once per HTF OCL, or per LTF OCL, for its life.
      life_slot_mtf_<stage>_<slot> : an HTF OCL bound to slot <slot> of its MTF setup (3 aggressive + 2 conservative)
      life_slot_ltf_<stage>_<slot> : an LTF OCL that went live in slot <slot> of its HTF OCL (3 aggressive + 2 conservative).
        The stage and slot come from the HTF context the planner drew when the LTF OCL went live.
    Refused decisions are not counted. Keys use the same stable parts as _count_lifecycle."""
    ltf_to_htf = {}
    cycle_htf = set()
    for cyc in cycles:
        if cyc.mtf_id is None or cyc.htf_id is None:
            continue
        mtf_key = str(cyc.mtf_id).split("|")[1]
        htf_key = f"{mtf_key}|{str(cyc.htf_id).split('|')[-1]}"
        cycle_htf.add(htf_key)
        for e in cyc.events:
            if e[0] in ("aggressive", "conservative"):
                ltf_to_htf[str(e[1])] = htf_key
    # HTF OCL cycles that the planner decided on, and the reason when it refused the MTF-slot binding.
    planned_htf = set()
    for d in plan:
        if d.level == "mtf" and d.event and d.event[0] == "htf_ocl":
            htf_id = str(d.event[1])
            planned_htf.add(f"{htf_id.split('|')[1]}|{htf_id.split('|')[-1]}")
            if d.refused is not None:
                reason = "".join(ch if ch.isalnum() else "_" for ch in str(d.refused))[:40]
                F.unique_hit(f"life_htf_refused_{reason}", f"{htf_id.split('|')[1]}|{htf_id.split('|')[-1]}")
    for htf_key in cycle_htf - planned_htf:
        F.unique_hit("life_htf_no_plan_decision", htf_key)
    for d in plan:
        if d.refused is not None:
            continue
        if d.level == "mtf" and d.event and d.event[0] == "htf_ocl" and d.slot is not None:
            htf_id = str(d.event[1])
            htf_key = f"{htf_id.split('|')[1]}|{htf_id.split('|')[-1]}"
            F.unique_hit(f"life_slot_mtf_{d.stage}_{d.slot}", htf_key)
            # distinct HTF OCLs bound to any MTF slot, and (OCL, slot) pairs: pairs - distinct = extra bindings
            F.unique_hit("life_slot_mtf_distinct", htf_key)
            F.unique_hit("life_slot_mtf_pairs", f"{htf_key}|{d.stage}_{d.slot}")
        elif d.level == "ltf" and d.stage == "leaf_aggressive" and d.context and len(d.context) > 1 and d.context[1]:
            stage, slot = d.context[1][0], d.context[1][1]
            htf_key = ltf_to_htf.get(str(d.event[1]))
            if htf_key is not None and slot is not None:
                F.unique_hit(f"life_slot_ltf_{stage}_{slot}", f"{htf_key}|{d.event[1]}")
                F.unique_hit("life_slot_ltf_distinct", f"{htf_key}|{d.event[1]}")
                F.unique_hit("life_slot_ltf_pairs", f"{htf_key}|{d.event[1]}|{stage}_{slot}")
        # LTF trigger leaves (accepted allocations), counted once per LTF OCL and leaf kind, in the LTF slot that
        # leaf sits in. The aggressive leaf is the aggressive touch; the conservative leaf is the conservative touch.
        if d.level == "ltf" and d.stage in ("leaf_aggressive", "leaf_conservative") and d.context and len(d.context) > 1 \
                and d.context[1]:
            stage, slot = d.context[1][0], d.context[1][1]
            htf_key = ltf_to_htf.get(str(d.event[1]))
            leaf = d.stage.replace("leaf_", "")
            if htf_key is not None and slot is not None:
                F.unique_hit(f"life_trig_{leaf}_{stage}_{slot}", f"{htf_key}|{d.event[1]}")
                F.unique_hit(f"life_trig_{leaf}_distinct", f"{htf_key}|{d.event[1]}")   # one per LTF OCL and leaf kind


def _leaf_marker(active: bool, cycle, name: str, ocl_id):
    """Returns a function that records one lifetime outcome for one LTF leaf (aggressive or conservative), keyed by
    the stable HTF key and the LTF id. Each leaf gets exactly one outcome per run, the first one reached."""
    if not active:
        return lambda outcome: None
    leaf = "aggressive" if name in ("aggressive", "ltf_agg_touch") else "conservative"   # cycle events use the short names
    htf_id = str(cycle.htf_id)
    key = f"{htf_id.split('|')[1]}|{htf_id.split('|')[-1]}|{ocl_id}"
    done = [False]

    def mark(outcome: str) -> None:
        # the cycle can report a touch after its bar (seen first on a later bar): one outcome per leaf, at first sighting
        if not done[0] and F.first_time(f"life_leaf_seen_{leaf}", key):
            done[0] = True
            F.unique_hit(f"life_leaf_{leaf}_{outcome}", key)
    return mark


def _count_lifecycle_orders(orders) -> None:
    for o in orders:
        F.unique_hit("life_4_order_offered", f"{o.ocl_id}|{o.price:.6f}")


def _count_level_slots(plan: list, newest) -> None:
    """Counts, on the newest bar, every LTF touch that was allocated, by the MTF, HTF and LTF level it belongs to
    (plan rev 3). Aggressive and conservative touches both count. Each distinct LTF OCL and touch kind counts once.
    Names: mtf_<stage>_ocl_<slot>, htf_<stage>_ocl_<slot>, ltf_<kind>. The HTF names keep the old htf_* spelling."""
    for d in plan:
        if d.event[0] not in TOUCH_EVENT or d.refused is not None or d.event[-1] != newest:
            continue
        key = f"{d.event[1]}|{d.event[0]}"
        ctx = d.context if d.context else ()
        mtf = ctx[0] if len(ctx) > 0 else None
        htf = ctx[1] if len(ctx) > 1 else None
        if mtf:
            F.unique_hit(f"mtf_{mtf[0]}_ocl_{mtf[1]}", key)
        if htf and htf[1] is not None and htf[1] <= (T.HTF_AGGRESSIVE_COUNT if htf[0] == T.AGGRESSIVE
                                                    else T.HTF_CONSERVATIVE_COUNT):
            F.unique_hit(f"htf_{htf[0]}_ocl_{htf[1]}", key)
        F.unique_hit("ltf_aggressive" if d.event[0] == "ltf_agg_touch" else "ltf_conservative", key)


def _mtf_tier(d) -> Optional[str]:
    """The MTF entry tier of an LTF touch: the stage of the MTF OCL it belongs to (tree context[0][0])."""
    ctx = d.context[0] if d.context else None
    stage = ctx[0] if ctx else None
    return stage if stage in TIERS else None


def _exit_rule_configured(tier: str, target_rr: Optional[float], trail_enabled: bool) -> bool:
    if tier == "aggressive":
        return target_rr is not None
    return bool(trail_enabled)


def newest_orders(kind: str, mtf: pd.DataFrame, htf: pd.DataFrame, ltf: pd.DataFrame, *, equity: float,
                  spec: LotSpec, allocation_pct: float, aggressive_share: float = 0.60,
                  loss_ceiling: float = 0.005, per_order_cap: float = 0.004, buffer_room: Optional[float] = None,
                  atr_by_time: Optional[Dict[object, float]] = None, atr_mult: float = 1.0,
                  buffer_pct: float = 0.05, sl_atr_mult: float = 0.5, broker_atr_mult: float = 1.0,
                  htf_atr_by_time: Optional[Dict[object, float]] = None,
                  target_rr: Optional[float] = None,
                  trail_enabled: bool = True, catch_up_bars: int = 1,
                  catch_up_max_atr: float = 0.5, sweep: bool = True) -> List[Order]:
    """Orders placed on the newest closed LTF bar by the ladder. Empty list = nothing to place (fail closed).

    Each order carries its MTF entry tier. An aggressive order needs a fixed RR target (target_rr); a conservative
    order needs the trailing stop. An order whose exit rule is not configured is refused before any broker action."""
    ev = C.run(kind, mtf, htf, ltf, sweep_on=sweep)
    if ev is None:
        F.block("no_htf_sweep")
        return []
    if not ev.cycles:
        F.block("no_htf_cycle")
        return []
    F.hit("htf_sweep_ok")
    F.unique_hit("htf_sweep_ok", ev.cycles[0].htf_key_time)   # distinct HTF sweeps: keyed by their HTF key touch
    if equity is None or equity <= 0:
        F.block("no_equity")
        return []
    plan = T.plan(ev.tree_events, allocation_pct, aggressive_share)
    if F.active():
        _count_unique_events(plan, ev.tree_events)
    decisions = {(d.event[0], d.event[1], d.event[-1]): d for d in plan}
    htf_of = {str(e[1]): str(e[2]) for e in ev.tree_events if e[0] == "ltf_ocl" and len(e) > 2}   # LTF OCL -> its HTF OCL
    newest = ltf.index[-1]
    # Audit 2026-12-12: orders are offered on the newest closed bar and on up to catch_up_bars-1 earlier bars, so a
    # cycle that runs late (or a transient refusal) does not lose the setup. An older touch is offered only while the
    # newest close is still within catch_up_max_atr ATR above its level (a BUY); otherwise the move has already gone.
    side = side_of(kind)                                  # plan rev 2 (Step 4b): the SELL order mirrors the BUY one
    span = max(1, min(int(catch_up_bars), len(ltf)))
    earliest = ltf.index[-span]
    last_close = float(ltf["close"].iloc[-1])
    newest_atr = atr_by_time.get(newest) if atr_by_time is not None else None
    book = LadderBook(equity=float(equity), htf_low=ev.cycles[0].htf_low, loss_ceiling=loss_ceiling,
                      per_order_cap=per_order_cap, side=side)
    fresh: List[Order] = []
    trigger = False                                       # a touch on the newest closed LTF bar
    for cycle in ev.cycles:
        book.htf_low = float(cycle.htf_low)
        book.new_htf_cycle()
        for name, ocl_id, price, t in cycle.events:
            if name == "invalidated":
                book.invalidate(ocl_id)
                continue
            if name not in TOUCH_EVENT:
                continue
            # Counters look only at the newest bar; the book still sees every touch, as before.
            on_newest = t == newest
            trigger = trigger or on_newest
            # One outcome per leaf, decided on its touch bar (the first bar the leaf is seen). Reporting only.
            leaf_mark = _leaf_marker(F.active(), cycle, name, ocl_id)     # first sighting only (see _leaf_marker)
            if on_newest:
                F.unique_hit("ltf_trigger_ok", ocl_id)      # one event per LTF touch on the newest bar
            d = decisions.get((TOUCH_EVENT[name], ocl_id, t))
            if d is None or d.refused is not None or d.fraction <= 0:
                leaf_mark("plan_none" if d is None else f"plan_{d.refused}" if d.refused is not None else "plan_no_fraction")
                if on_newest:
                    F.block("no_plan" if d is None else f"plan:{d.refused}" if d.refused is not None else "no_fraction")
                continue
            tier = _mtf_tier(d)
            if tier is None:
                leaf_mark("no_tier")
                if on_newest:
                    F.block("no_tier")
                continue
            if not _exit_rule_configured(tier, target_rr, trail_enabled):
                leaf_mark("no_target_rr" if target_rr is None else "exit_rule_off")
                if on_newest:                             # fail closed: the tier's exit rule is off
                    F.block("no_target_rr" if target_rr is None else "exit_rule_off")
                continue
            # owner, 2026-12-12: the stop buffer is the HTF ATR, read at the bar of this HTF OCL (its key touch)
            atr_htf = htf_atr_by_time.get(cycle.htf_key_time) if htf_atr_by_time is not None else None
            levels = stop_levels_side(side, float(cycle.htf_low), atr_htf, sl_atr_mult, broker_atr_mult)
            if levels is None:                            # no ATR (or a bad input): no order (fail closed)
                leaf_mark("no_atr_for_stop")
                if on_newest:
                    F.block("no_atr_for_stop")
                continue
            # the distance to the broker level, sized and placed alike: below the entry for a BUY, above it for a SELL
            stop = (levels[1] - float(price)) if side == "SELL" else (float(price) - levels[1])
            if stop <= 0:
                leaf_mark("broker_level_above_entry")
                if on_newest:
                    F.block("broker_level_above_entry")
                continue
            order, why = book.place(ocl_id, float(price), d.fraction, stop, spec, buffer_room=buffer_room,
                                    tier=tier)
            if order is None:
                leaf_mark(f"book_{why}")
                if on_newest:
                    F.block("min_lot_skip" if why == "below_min_lot" else why)
                continue
            order.attr = attribution(d, ocl_id, TOUCH_EVENT[name], htf_of)   # plan rev 3: which MTF / HTF / LTF OCL
            book.record_fill(order, order.lots)     # full fill assumed for the replay
            if F.active():                         # the order passed book sizing at some point (NOT an order sent)
                F.unique_hit(f"life_leaf_passed_book_sizing_{'aggressive' if name == 'aggressive' else 'conservative'}",
                             f"{str(cycle.htf_id).split('|')[1]}|{str(cycle.htf_id).split('|')[-1]}|{ocl_id}")
            if t == newest:
                leaf_mark("offered")
                fresh.append(order)
            elif t >= earliest and newest_atr is not None and (
                    last_close >= float(price) - catch_up_max_atr * newest_atr if side == "SELL"
                    else last_close <= float(price) + catch_up_max_atr * newest_atr):
                leaf_mark("offered_catch_up")
                if not on_newest:                  # first seen on a later bar, offered through catch-up
                    F.unique_hit("life_leaf_later_offered", f"{name}|{ocl_id}")
                fresh.append(order)                 # catch-up: still within reach of its level (fail closed otherwise)
            else:
                leaf_mark("catch_up_dropped" if t < earliest else "catch_up_price_too_far")

    if F.active():
        _count_substages(ev.tree_events, newest)
        _count_plan_slots(plan, newest)
        _count_ocl_ordinals(plan, newest)           # owner-pinned ordinal counter (tests/test_seq_funnel.py)
        _count_level_slots(plan, newest)            # plan rev 3: every level, both touch kinds
        _count_lifecycle(ev.cycles)                 # lifetime counts: each parent counted once (see below)
        _count_slot_lifetimes(plan, ev.cycles)      # slot-level lifetime counts
    if trigger:
        F.hit("ltf_trigger_ok")
    else:
        F.block("no_ltf_trigger")
    if fresh:
        F.hit("risk_rr_ok")
        for o in fresh:
            F.unique_hit("risk_rr_ok", f"{o.ocl_id}|{o.price}")
    if F.active():
        _count_lifecycle_orders(fresh)
    return fresh


def _count_plan_slots(plan, newest) -> None:
    """Audit 2026-12-12: every OCL refused on the newest bar is counted with its reason, and every slot is counted
    by its number. An LTF OCL's HTF slot is drawn when it goes live, so it is counted at its aggressive touch.
    Each event is counted once, keyed by its id."""
    for d in plan:
        if d.event[-1] != newest:
            continue
        ocl_id = d.event[1]
        if d.refused is not None and d.event[0] in ("htf_ocl", "ltf_ocl", "ltf_agg_touch"):
            F.unique_hit(f"refused_{d.event[0]}:{d.refused}", ocl_id)
        if d.refused is None and d.event[0] == "ltf_agg_touch" and len(d.context) > 1 and d.context[1]:
            stage, slot, _ = d.context[1]
            F.unique_hit(f"htf_{stage}_slot_{slot}", ocl_id)
        elif d.refused is None and d.stage is not None and d.slot is not None and d.event[0] == "htf_ocl":
            F.unique_hit(f"{d.level}_{d.stage}_slot_{d.slot}", ocl_id)
