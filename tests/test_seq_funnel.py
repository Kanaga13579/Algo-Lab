"""Gate-funnel counters (seq/funnel.py and the counted ladder path). Counting must be exact and must never change an
order: the counts are checked against what newest_orders really returns, seed by seed."""
import pandas as pd

from algolab.framework.strategies.ladder.book import LotSpec
from algolab.framework.strategies.seq import funnel as F
from algolab.framework.strategies.seq import ladder_feed as LF
from test_seq_cycle import frames

SPEC = LotSpec(contract_size=100_000, lot_step=0.01, min_lot=0.01, max_lots=50.0, rate=1.0)


def atr_for(ltf, value=0.0020):
    return {t: value for t in ltf.index}


def test_counts_outside_a_collector_are_dropped():
    F.hit("bars_evaluated")
    F.block("no_ladder")
    with F.collect() as f:
        assert f.as_dict()["gates"]["bars_evaluated"] == 0


def test_collect_counts_and_nests():
    with F.collect() as outer:
        F.hit("bars_evaluated", 2)
        with F.collect() as inner:
            F.hit("bars_evaluated")
            F.block("no_ltf_trigger")
        F.block("no_equity")
    assert outer.as_dict() == {"gates": {**{g: 0 for g in F.GATES}, "bars_evaluated": 2},
                               "substages": {s: 0 for s in F.SUBSTAGES},
                               "per_bar": {**{n: 0 for n in (*F.GATES, *F.SUBSTAGES)}, "bars_evaluated": 2},
                               "blocks": {"no_equity": 1}}
    assert inner.as_dict()["gates"]["bars_evaluated"] == 1
    assert inner.as_dict()["blocks"] == {"no_ltf_trigger": 1}


def test_substages_are_zero_filled_and_counted_only_inside_a_collector():
    F.hit("ltf_pattern_found")                    # outside a collector: dropped
    assert not F.active()
    with F.collect() as f:
        assert F.active()
        F.hit("mtf_conservative_touch")
        F.hit("stopout_htf_ocl", 2)
    d = f.as_dict()
    assert set(d["substages"]) == set(F.SUBSTAGES)
    assert d["substages"]["mtf_conservative_touch"] == 1
    assert d["substages"]["stopout_htf_ocl"] == 2
    assert d["substages"]["ltf_pattern_found"] == 0
    assert "stopout_htf_ocl" not in d["gates"]    # sub-stages never feed the gate chain


def test_group_exits_are_classified_by_how_the_group_closed():
    from algolab.framework.protect import Protection
    from algolab.framework.strategies.ladder.group import Child, EXIT_FIXED_RR, EXIT_TRAIL, PositionGroup

    def make(mode, trail=None):
        g = PositionGroup(group_id="g", symbol="EURUSD", htf_low=1.0, protection=Protection(), target_rr=2.0,
                          exit_mode=mode, children=[Child(ticket=1, lots=0.1, price=1.1)])
        g.trail = trail
        return g

    with F.collect() as f:
        assert make(EXIT_FIXED_RR)._close_all("TP") == "TP"           # aggressive target
        assert make(EXIT_TRAIL, trail=1.2)._close_all("TRAIL") == "TRAIL"   # trail above average: in profit
        assert make(EXIT_TRAIL, trail=1.05)._close_all("TRAIL") == "TRAIL"  # trail below average: not counted
        assert make(EXIT_TRAIL)._close_all("SL") == "SL"              # HTF stop-out
    s = f.as_dict()["substages"]
    assert s["aggressive_target_hit"] == 1
    assert s["conservative_trailed_target_hit"] == 1
    assert s["stopout_htf_ocl"] == 1


def test_group_exit_outside_a_collector_changes_nothing():
    from algolab.framework.protect import Protection
    from algolab.framework.strategies.ladder.group import Child, EXIT_FIXED_RR, PositionGroup
    g = PositionGroup(group_id="g", symbol="EURUSD", htf_low=1.0, protection=Protection(), target_rr=2.0,
                      exit_mode=EXIT_FIXED_RR, children=[Child(ticket=1, lots=0.1, price=1.1)])
    assert g._close_all("TP") == "TP" and g.closed and g.closed_lots == 0.1


def test_substage_implications_hold_on_every_seed():
    # Per bar (one newest_orders call): a sweep needs an HTF swing; the LTF window is only checked after a sweep.
    for seed in range(60):
        m, h, l = frames(seed)
        with F.collect() as f:
            LF.newest_orders("egpattern_open", m, h, l, equity=10_000, spec=SPEC, allocation_pct=2.5,
                             buffer_room=0.01, atr_by_time=atr_for(l))
        d = f.as_dict()
        sweep, swing, window = d["gates"]["htf_sweep_ok"], d["substages"]["htf_swing_found"], \
            d["substages"]["ltf_window_checked"]
        assert sweep <= swing, seed                  # one swing check per call at most
        assert (window > 0) <= sweep, seed           # the window is only scanned once a cycle exists


def _bottom_fail_frame(confirm):
    # Owner rule (2026-12-16, corrected): C1 green; C2 and the break candle C3 each over 50 % body; C2 green; C3 red closing below C2's
    # open (1.075). Level = lowest body bottom C1 to C3 = 1.069. Confirm level = highest body top of C2 to C3 = 1.088.
    # C4 is the confirm candle.
    rows = [(1.075, 1.082, 1.074, 1.080), (1.075, 1.090, 1.074, 1.088), (1.086, 1.087, 1.068, 1.069), confirm]
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"],
                        index=pd.date_range("2026-01-01", periods=4, freq="5min"))


def test_sell_fail_bottom_is_an_ltf_candidate_once_confirmed():
    from algolab.framework.strategies.seq import patterns as P
    # A green confirm (body over 50 %) closing above the confirm level 1.088: the bottom fail is a candidate, keyed at its level.
    got = [o for o in P.ltf_patterns(_bottom_fail_frame((1.080, 1.095, 1.079, 1.092)), 2) if o.get("level") == 1.069]
    assert len(got) == 1
    assert got[0]["key_level"] == 1.069 and got[0]["touch_from"] == 4     # touchable from the bar after confirm


def test_sell_fail_bottom_voided_by_a_red_confirm_is_not_a_candidate():
    from algolab.framework.strategies.seq import patterns as P
    # A red close above the confirm level voids the fail: no bottom candidate.
    got = [o for o in P.ltf_patterns(_bottom_fail_frame((1.095, 1.097, 1.090, 1.092)), 2) if o.get("level") == 1.069]
    assert got == []


def test_ocl_ordinals_follow_the_ladder_tree_numbering():
    from algolab.framework.strategies.ladder import tree as T
    # Owner rule (2026-12-12): under one HTF OCL, 3 aggressive LTF OCLs, then 2 conservative. An LTF OCL draws its HTF slot
    # when it goes live (its aggressive touch). a, b, c go live aggressive; d, e go live conservative; f is refused.
    ev = [("htf_ocl", "H1"), ("ltf_ocl", "a"), ("ltf_agg_touch", "a", 1),
          ("ltf_ocl", "b"), ("ltf_agg_touch", "b", 2), ("ltf_ocl", "c"), ("ltf_agg_touch", "c", 3),
          ("htf_cons_touch",), ("ltf_ocl", "d"), ("ltf_agg_touch", "d", 5),
          ("ltf_ocl", "e"), ("ltf_agg_touch", "e", 6), ("ltf_ocl", "f"), ("ltf_agg_touch", "f", 7)]
    plan = T.plan(ev, 2.5)
    expected = {"a": "htf_aggressive_ocl_1", "c": "htf_aggressive_ocl_3",
                "d": "htf_conservative_ocl_1", "e": "htf_conservative_ocl_2"}
    for newest, name in expected.items():
        with F.collect() as f:
            LF._count_ocl_ordinals(plan, _touch_time(ev, newest))   # counted only on the newest bar
        s = f.as_dict()["substages"]
        assert s[name] == 1 and sum(s.values()) == 1, newest
    with F.collect() as f:
        LF._count_ocl_ordinals(plan, _touch_time(ev, "f"))         # refused: nothing counted
    assert sum(f.as_dict()["substages"].values()) == 0


def _touch_time(ev, ocl):
    return next(e[-1] for e in ev if e[0] == "ltf_agg_touch" and e[1] == ocl)


def test_a_new_htf_ocl_restarts_the_ocl_ordinals():
    from algolab.framework.strategies.ladder import tree as T
    ev = [("htf_ocl", "H1"), ("ltf_ocl", "a"), ("ltf_agg_touch", "a", 1), ("htf_invalidated",),
          ("htf_ocl", "H2"), ("ltf_ocl", "c"), ("ltf_agg_touch", "c", 2)]
    plan = T.plan(ev, 2.5)
    with F.collect() as f:
        LF._count_ocl_ordinals(plan, 2)
    assert f.as_dict()["substages"]["htf_aggressive_ocl_1"] == 1   # the second level starts at 1, not 2


def test_flat_data_is_blocked_at_the_htf_sweep():
    flat = pd.DataFrame({"open": 1.1, "high": 1.1, "low": 1.1, "close": 1.1},
                        index=pd.date_range("2026-01-01", periods=50, freq="15min"))
    with F.collect() as f:
        assert LF.newest_orders("egpattern_open", flat, flat, flat, equity=10_000, spec=SPEC,
                                allocation_pct=2.5, buffer_room=0.01, atr_by_time={}) == []
    d = f.as_dict()
    assert d["gates"]["htf_sweep_ok"] == 0 and d["gates"]["orders_emitted"] == 0
    assert d["blocks"] == {"no_htf_sweep": 1}


def test_every_bar_is_counted_once_and_totals_are_exact():
    # Fixture seeds 0-59 for egpattern_open: 1 bar has no HTF sweep, 59 have a sweep but no newest-bar trigger.
    # (Was 19 / 41 before 2026-12-12: an HTF OCL whose key was untouched hid a later touched OCL. Was 11 / 49 before
    # MTF and HTF setups stayed live until invalidation: every live MTF setup now gets its own HTF search.)
    # No seed gives an order here, so the order path is covered by the counts staying at zero.
    totals = {"htf_sweep_ok": 0, "ltf_trigger_ok": 0, "risk_rr_ok": 0, "no_htf_sweep": 0, "no_ltf_trigger": 0}
    for seed in range(60):
        m, h, l = frames(seed)
        with F.collect() as f:
            out = LF.newest_orders("egpattern_open", m, h, l, equity=10_000, spec=SPEC, allocation_pct=2.5,
                                   buffer_room=0.01, atr_by_time=atr_for(l))
        d = f.as_dict()
        assert out == []
        for g in ("htf_sweep_ok", "ltf_trigger_ok", "risk_rr_ok"):
            totals[g] += d["gates"][g]
        for r in ("no_htf_sweep", "no_ltf_trigger"):
            totals[r] += d["blocks"].get(r, 0)
        # a bar either passes the HTF sweep or is blocked there, never both
        assert (d["gates"]["htf_sweep_ok"] == 1) != ("no_htf_sweep" in d["blocks"])
    # owner (2026-12-12, option A): a sweep counts only if an OCL forms before a close under its low. 28 bars whose
    # sweep was voided that way no longer count (was 59 sweeps).
    assert totals == {"htf_sweep_ok": 31, "ltf_trigger_ok": 0, "risk_rr_ok": 0,
                      "no_htf_sweep": 29, "no_ltf_trigger": 31}


def test_zero_equity_is_blocked_after_the_htf_sweep():
    m, h, l = frames(0)
    with F.collect() as f:
        assert LF.newest_orders("egpattern_open", m, h, l, equity=0, spec=SPEC, allocation_pct=2.5,
                                buffer_room=0.01, atr_by_time=atr_for(l)) == []
    d = f.as_dict()
    if d["gates"]["htf_sweep_ok"]:
        assert d["blocks"] == {"no_equity": 1}
    else:
        assert d["blocks"] == {"no_htf_sweep": 1}


def test_gates_count_events_once_and_per_bar_is_kept_separately():
    with F.collect() as f:
        for _ in range(5):                       # the same setup, seen on five bars
            F.hit("mtf_setup_ok")
            F.unique_hit("mtf_setup_ok", "2026-01-07 10:00")
        F.unique_hit("mtf_setup_ok", "2026-01-07 11:00")   # a second, distinct setup
    d = f.as_dict()
    assert d["gates"]["mtf_setup_ok"] == 2                 # events
    assert d["per_bar"]["mtf_setup_ok"] == 5               # the old per-bar count, kept for comparison
