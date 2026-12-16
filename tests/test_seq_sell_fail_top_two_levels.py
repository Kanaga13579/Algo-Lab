"""seq_ocl_sell_fail_top has two MTF levels (owner, 2026-12-16):
aggressive = highest body top of C2 to C3; conservative = open of C2. Each is touched separately, aggressive first."""
import pandas as pd

from algolab.framework.strategies.seq import cycle as C
from algolab.framework.strategies.seq import sequence as Q
from seq_fixtures import SF_C2, T0, mtf_frame


def test_top_levels_are_highest_body_top_and_c2_open():
    m = mtf_frame("ocl_top")
    end, aggressive = Q.newest_setup(m, "ocl_top")
    assert aggressive == max(max(o, c) for o, _, _, c in [SF_C2, (1.0985, 1.0990, 1.0890, 1.0900)])   # 1.0990
    assert Q.mtf_conservative(m, "ocl_top", end) == SF_C2[0]                                        # 1.0950


def test_top_aggressive_touch_comes_before_the_conservative_touch():
    m = mtf_frame("ocl_top")
    aggressive_t, inval_t, _ = C.mtf_touch("ocl_top", m)
    # A later bar that covers only the conservative level 1.0950, not the aggressive 1.0990.
    mins = int((m.index[-1] - T0) / pd.Timedelta(minutes=1))
    new_time = T0 + pd.Timedelta(minutes=mins + 15)
    row = {"open": 1.0960, "high": 1.0970, "low": 1.0940, "close": 1.0965}
    m2 = pd.concat([m, pd.DataFrame([row], index=[new_time])])
    t2, inv2, _ = C.mtf_touch("ocl_top", m2)
    assert t2 == aggressive_t                                            # the aggressive touch is first
    assert C.mtf_cons_touch_time("ocl_top", m2, t2, inv2) == new_time    # then the conservative touch
