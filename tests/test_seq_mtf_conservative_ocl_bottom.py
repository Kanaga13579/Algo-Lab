"""ocl_bottom (seq_ocl_sell_fail_bottom) is conservative only (owner rule 2026-12-16): no aggressive phase.
Its MTF conservative level is the lowest body bottom from C1 to the break candle, the same price as its setup level.
The conservative touch is the touch itself, so the gate is conservative from the first touch and every OCL it
produces is a conservative one (tier: trail exit)."""
import pandas as pd

from algolab.framework.strategies.seq import cycle as C
from algolab.framework.strategies.seq import patterns as P
from algolab.framework.strategies.seq import sequence as Q
from seq_fixtures import mtf_frame


def test_ocl_bottom_mtf_conservative_is_the_lowest_body_bottom_c1_to_break():
    m = mtf_frame("ocl_bottom")
    end, level = Q.newest_setup(m, "ocl_bottom")
    cons = Q.mtf_conservative(m, "ocl_bottom", end)
    assert cons == P.ocl_fail_bottom_level(m, end)["conservative"]
    assert cons == level                                       # conservative only: the same price


def test_ocl_bottom_conservative_touch_is_the_touch_itself():
    m = mtf_frame("ocl_bottom")
    touch_time, inval_time, _ = C.mtf_touch("ocl_bottom", m)
    assert C.mtf_cons_touch_time("ocl_bottom", m, touch_time, inval_time) == touch_time


def test_ocl_bottom_cycle_has_no_aggressive_mtf_phase():
    """Its MTF conservative touch is recorded at the setup touch, so the tree never gives it an aggressive slot."""
    from algolab.framework.strategies.ladder import tree as T
    m = mtf_frame("ocl_bottom")
    touch_time, inval_time, _ = C.mtf_touch("ocl_bottom", m)
    events = [("mtf_cons_touch", f"mtf|{touch_time}", touch_time), ("htf_ocl", "h", f"mtf|{touch_time}", touch_time)]
    decisions = T.plan(events, 2.5)
    htf = [d for d in decisions if d.event[0] == "htf_ocl"][0]
    assert htf.stage == T.CONSERVATIVE
