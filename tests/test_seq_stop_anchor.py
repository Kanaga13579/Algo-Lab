"""Phase 3: guide stop anchors (Opal Lab Strategy Guide FINAL v3, step 8). Fixtures: seq_fixtures (sell shapes)."""
import pytest

from algolab.framework.strategies.seq import cycle as C
from algolab.framework.strategies.seq import ladder_feed as LF
from seq_fixtures import FILL_M, SELL_C1, SELL_C2, SELL_C3, mtf_frame


def test_engulf_fail_stop_is_the_htf_low_not_a_pattern_anchor():
    # Owner: Engulf-Fail stop = HTF low minus buffer (the candle before the green is the MTF invalidation level).
    assert C.mtf_stop_anchor("egpattern_body", mtf_frame("egpattern_body")) is None


def test_engulf_fail_mtf_invalidation_is_the_low_of_the_candle_before_green():
    # Fixture: green at index 3, so the candle one before it is index 2 (FILL_M, low 1.1090).
    assert C.setup_low(mtf_frame("egpattern_body"), "egpattern_body", 4) == pytest.approx(FILL_M[2])


def test_top_stop_is_the_htf_low_not_a_pattern_anchor():
    # Owner: TOP stop = HTF OCL low minus buffer. The C1 low is the MTF invalidation level, not the stop.
    assert C.mtf_stop_anchor("ocl_top", mtf_frame("ocl_top")) is None


def test_top_mtf_invalidation_is_the_low_of_c1():
    assert C.setup_low(mtf_frame("ocl_top"), "ocl_top", 5) == pytest.approx(SELL_C1[2])


def test_bottom_stop_is_the_htf_ocl_low_not_a_pattern_anchor():
    # Owner: BOTTOM stop = HTF OCL low minus buffer. The MTF invalidation level is separate (see below).
    assert C.mtf_stop_anchor("ocl_bottom", mtf_frame("ocl_bottom")) is None


def test_bottom_mtf_invalidation_is_the_lowest_low_from_c2_to_the_confirm_candle():
    # C2 low 1.1040, C3 low 1.1010, confirm low 1.1065 (fixture row 6). C1 (1.0990) is excluded.
    assert C.setup_low(mtf_frame("ocl_bottom"), "ocl_bottom", 5) == pytest.approx(min(SELL_C2[2], SELL_C3[2], 1.1065))


def test_bottom_mtf_invalidation_includes_candles_between_c3_and_the_confirm():
    # Owner: not only the three OCL candles. An extra candle between C3 and the confirm counts if it is lower.
    from seq_fixtures import frame as mk
    between = (1.1000, 1.1005, 1.0960, 1.1002)          # low 1.0960; closes below the pattern high 1.1110
    confirm = (1.1070, 1.1130, 1.1065, 1.1125)          # green, closes above the pattern high
    rows = [SELL_C1, SELL_C2, SELL_C3, between, confirm]
    df = mk(rows, [15 * i for i in range(len(rows))])
    assert C.setup_low(df, "ocl_bottom", 2) == pytest.approx(1.0960)
