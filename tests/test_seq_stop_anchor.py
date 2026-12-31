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


def test_bottom_stop_is_the_lowest_low_from_c1_to_the_confirm_candle():
    # Owner table: BOTTOM stop = lowest low from C1 to the confirm candle (C1 1.0990 is the lowest).
    expected = min(SELL_C1[2], SELL_C2[2], SELL_C3[2], 1.1065)
    assert C.mtf_stop_anchor("ocl_bottom", mtf_frame("ocl_bottom")) == pytest.approx(expected)


@pytest.mark.parametrize("kind", ["egpattern_open", "ocl_key"])
def test_buy_kinds_keep_the_htf_low(kind):
    assert C.mtf_stop_anchor(kind, mtf_frame(kind)) is None


def test_no_setup_no_anchor():
    flat = mtf_frame("egpattern_open")
    flat.loc[:, ["open", "high", "low", "close"]] = 1.1
    assert C.mtf_stop_anchor("egpattern_body", flat) is None


class _Ev:
    def __init__(self, anchor, htf_low):
        self.stop_anchor = anchor
        self.cycles = [type("Cy", (), {"htf_low": htf_low})()]


class _Cy:
    def __init__(self, htf_low):
        self.htf_low = htf_low


def test_stop_level_uses_the_anchor_when_there_is_one():
    assert LF._stop_level(_Ev(1.0990, 1.0850), _Cy(1.0850)) == pytest.approx(1.0990)


def test_stop_level_falls_back_to_the_htf_low_for_buy_kinds():
    assert LF._stop_level(_Ev(None, 1.0850), _Cy(1.0850)) == pytest.approx(1.0850)


def test_htf_invalidation_still_uses_the_htf_low():
    # The anchor is for the order stop only. The HTF cycle's own invalidation keeps the HTF swing low.
    import inspect
    src = inspect.getsource(C.run)
    assert "htf_invalid_time(htf, hp, low)" in src
    assert "htf_low=low" in src or "htf_low=low," in src
