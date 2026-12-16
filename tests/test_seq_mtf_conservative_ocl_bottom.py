"""ocl_bottom (seq_ocl_sell_fail_bottom) had no MTF conservative level, so its conservative touch never fired (audit
2026-12-16). It now uses the OCL's conservative level, the same rule as ocl_key: the lowest body bottom of the pattern."""
import pandas as pd

from algolab.framework.strategies.seq import cycle as C
from algolab.framework.strategies.seq import patterns as P
from algolab.framework.strategies.seq import sequence as Q
from seq_fixtures import T0, mtf_frame


def test_ocl_bottom_mtf_conservative_is_the_ocl_conservative_level():
    m = mtf_frame("ocl_bottom")
    end, _ = Q.newest_setup(m, "ocl_bottom")
    assert Q.mtf_conservative(m, "ocl_bottom", end) == P.ocl_rrg(m, end)["conservative"]
    assert Q.mtf_conservative(m, "ocl_bottom", end) is not None


def test_ocl_bottom_conservative_touch_arms_the_gate():
    m = mtf_frame("ocl_bottom")
    touch_time, inval_time, _ = C.mtf_touch("ocl_bottom", m)
    cons = Q.mtf_conservative(m, "ocl_bottom", Q.newest_setup(m, "ocl_bottom")[0])
    # Before any later bar covers the conservative level, the conservative touch has not happened.
    assert C.mtf_cons_touch_time("ocl_bottom", m, touch_time, inval_time) is None
    # One later MTF bar whose range covers the conservative level, and whose close stays above the invalidation low.
    last_minutes = int((m.index[-1] - T0) / pd.Timedelta(minutes=1))
    new_time = T0 + pd.Timedelta(minutes=last_minutes + 15)
    row = {"open": cons + 0.0010, "high": cons + 0.0020, "low": cons - 0.0005, "close": cons + 0.0012}
    m2 = pd.concat([m, pd.DataFrame([row], index=[new_time])])
    touch2, inval2, _ = C.mtf_touch("ocl_bottom", m2)
    assert C.mtf_cons_touch_time("ocl_bottom", m2, touch2, inval2) == new_time
