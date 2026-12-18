"""Pattern event counts (owner, 2026-12-18): every MTF, HTF and LTF pattern that forms is ONE event, counted once no
matter how many bars the window has moved; its aggressive touch is a status of that same pattern, not an extra event.
The counts are keyed by absolute times, so growing the window bar by bar gives the same set as one full-history run."""
import pandas as pd
import pytest

from algolab.framework import e2e
from algolab.framework.strategies.seq import funnel as F
from algolab.framework.strategies.seq import cycle as C
from algolab.framework.strategies.seq import sequence as Q


def _frames(seed):
    f = e2e.synthetic("EURUSD", 900, seed, ("M1", "M5", "M15"))
    return f["M15"], f["M5"], f["M1"]


@pytest.mark.parametrize("kind", ["egpattern_open", "ocl_key"])
def test_mtf_pattern_formed_is_counted_once_over_growing_windows(kind):
    m, h, l = _frames(4)
    full = {m.index[e] for e, _ in Q.all_setups(m, kind)}
    with F.collect() as f:
        for end in range(20, len(m) + 1):
            mw = m.iloc[:end]
            C.census_mtf(kind, mw)
    got = set(pd.DatetimeIndex(sorted(f.unique.get("mtf_pattern_formed", set()))))
    assert {str(x) for x in full} == f.unique.get("mtf_pattern_formed", set())
    # the aggressive touch is a status of the same patterns: its keys are a subset, never extra
    assert f.unique.get("mtf_aggressive_touch", set()) <= f.unique.get("mtf_pattern_formed", set())
    assert got or not full


def test_htf_ocl_stage_is_read_from_the_decision_not_left_unassigned():
    """Every accepted HTF OCL is split into aggressive or conservative (its MTF slot stage), never 'unassigned'."""
    from algolab.framework.strategies.ladder import tree as T
    from algolab.framework.strategies.seq import ladder_feed as LF
    events = [("mtf_cons_touch", "mtf|t|1", 1), ("htf_ocl", "htf|a", "mtf|t|1", 2)]
    plan = T.plan(events, 2.5, 0.6)
    with F.collect() as f:
        LF._count_unique_events(plan, events)
    assert f.unique.get("htf_ocl_formed_unassigned", set()) == set()
    assert f.unique.get("htf_ocl_formed_aggressive", set()) | f.unique.get("htf_ocl_formed_conservative", set())


def test_bottom_mtf_event_starts_at_the_touch_not_the_formation():
    """Owner (2026-12-18): a sell-fail bottom pattern is an event only after its key level is touched."""
    from algolab.framework.strategies.seq import cycle as Cy
    m, _, _ = _frames(4)
    touched = {m.index[end] for _t, _i, _p, end, _l in Cy.mtf_touches("ocl_bottom", m)}
    with F.collect() as f:
        Cy.census_mtf("ocl_bottom", m)
    assert f.unique.get("mtf_pattern_formed", set()) == {str(t) for t in touched}


def test_htf_formed_counts_only_events_inside_their_mtf_life():
    """Owner (open item 2): HTF OCLs that form after their MTF setup is invalidated are not budget events."""
    from algolab.framework.strategies.seq import cycle as Cy
    m, h, l = _frames(4)
    with F.collect() as f:
        ev = Cy.run("ocl_bottom", m, h, l)
    in_tree = {f"{str(e[2]).split('|')[1]}|{e[3]}" for e in ev.tree_events if e[0] == "htf_ocl"}
    assert f.unique.get("htf_ocl_formed", set()) == in_tree
