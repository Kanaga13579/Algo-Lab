"""Phase 3: guide stop anchors (Opal Lab Strategy Guide FINAL v3, step 8). Fixtures: seq_fixtures (sell shapes)."""
import pytest

from algolab.framework.strategies.seq import cycle as C
from algolab.framework.strategies.seq import ladder_feed as LF
from seq_fixtures import FILL_M, SELL_C1, SELL_C2, SELL_C3, mtf_frame


def test_engulf_fail_stop_is_the_low_of_the_candle_before_the_green_candle():
    # Fixture: green at index 3, sell engulf red at 4. The candle one before the green is index 2 (FILL_M).
    assert C.mtf_stop_anchor("egpattern_body", mtf_frame("egpattern_body")) == pytest.approx(FILL_M[2])


def test_top_stop_is_the_low_of_the_candle_before_the_confirm_candle():
    # Owner table: TOP stop = low of the candle one before the green (confirm) candle. Confirm is fixture row 6,
    # so the candle before it is row 5 = C3 (low 1.1010).
    assert C.mtf_stop_anchor("ocl_top", mtf_frame("ocl_top")) == pytest.approx(SELL_C3[2])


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
