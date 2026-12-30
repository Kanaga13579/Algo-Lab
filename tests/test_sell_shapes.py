"""Sell-side shapes (Opal Lab Strategy Guide FINAL v3). Numbers are the guide's reference chart values."""
import pandas as pd
import pytest

from algolab.framework.strategies.seq import sell_shapes as S


def frame(rows):
    """rows: (open, high, low, close) per bar."""
    idx = pd.date_range("2026-01-01", periods=len(rows), freq="4h")
    return pd.DataFrame(rows, index=idx, columns=["open", "high", "low", "close"])


# Reference sell OCL: C1 green, C2 green, C3 red closing below C2 open (154.552).
SELL_OCL = [
    (154.600, 155.00, 154.40, 154.914),   # C1 green
    (154.552, 154.85, 154.50, 154.80),    # C2 green, open 154.552
    (154.80, 154.85, 154.45, 154.48),     # C3 red, closes 154.48 < 154.552
]


def test_sell_ocl_detected_on_reference_shape():
    df = frame(SELL_OCL)
    assert S.sell_ocl(df, 2) is not None
    assert S.sell_ocl(df, 2)["key_level"] == pytest.approx(154.552)


def test_sell_ocl_reference_levels():
    lv = S.sell_ocl_levels(frame(SELL_OCL), 2)
    assert lv["top_level"] == pytest.approx(154.914)        # highest body top
    assert lv["bottom_level"] == pytest.approx(154.48)      # lowest body bottom
    assert lv["conservative_top"] == pytest.approx(154.552)  # C2 open
    assert lv["pattern_high"] == pytest.approx(155.00)
    assert lv["pattern_low"] == pytest.approx(154.40)
    assert lv["c1_low"] == pytest.approx(154.40)


def test_sell_ocl_has_no_body_condition():
    # C1 with a tiny body (doji-like) still qualifies: the guide has no body condition on OCL fails.
    rows = [(154.900, 155.00, 154.40, 154.910),           # body 0.01 of range 0.6
            (154.552, 154.85, 154.50, 154.80),
            (154.80, 154.85, 154.45, 154.48)]
    assert S.sell_ocl(frame(rows), 2) is not None


def test_buy_ocl_is_not_a_sell_ocl():
    # Buy OCL: C1 red, C2 red, C3 green closing above C2 open. Must NOT be read as a sell OCL.
    buy = [(155.00, 155.05, 154.40, 154.50), (154.50, 154.55, 154.10, 154.20), (154.20, 154.80, 154.15, 154.70)]
    assert S.sell_ocl(frame(buy), 2) is None


def test_sell_ocl_needs_c3_close_below_c2_open():
    rows = [SELL_OCL[0], SELL_OCL[1], (154.80, 154.90, 154.60, 154.60)]   # C3 closes above 154.552
    assert S.sell_ocl(frame(rows), 2) is None


def test_invalidation_for_ocl_is_green_close_above_pattern_high_without_body():
    df = frame(SELL_OCL + [(154.95, 155.25, 154.90, 155.15)])          # green, close above 155.00
    assert S.invalidated(df, 3, pattern_high=155.00, engulf=False)
    # Small-body green candle still invalidates an OCL (no body condition).
    small = frame(SELL_OCL + [(155.10, 155.20, 155.00, 155.12)])
    assert S.invalidated(small, 3, pattern_high=155.00, engulf=False)


def test_invalidation_for_engulf_needs_body_over_half():
    df = frame(SELL_OCL + [(155.10, 155.20, 155.00, 155.12)])          # body 0.02 of 0.2 range
    assert not S.invalidated(df, 3, pattern_high=155.00, engulf=True)
    good = frame(SELL_OCL + [(154.95, 155.25, 154.90, 155.15)])        # body 0.2 of 0.35 range
    assert S.invalidated(good, 3, pattern_high=155.00, engulf=True)


def test_red_candle_is_not_an_invalidation():
    df = frame(SELL_OCL + [(155.10, 155.20, 154.90, 154.95)])
    assert not S.invalidated(df, 3, pattern_high=155.00, engulf=False)


def test_sell_engulf_reference():
    # Green (154.552 -> 154.914), then red closing below the green's low (154.50).
    rows = [(154.00, 154.30, 153.90, 154.20),
            (154.552, 155.00, 154.50, 154.914),
            (154.914, 154.97, 154.33, 154.36)]
    df = frame(rows)
    assert S.is_sell_engulf(df, 2)
    assert not S.is_sell_engulf(df, 1)


def test_buy_engulf_is_not_a_sell_engulf():
    rows = [(154.914, 154.97, 154.33, 154.36),            # red
            (154.30, 155.00, 154.25, 154.95)]             # green closes above the red high
    assert not S.is_sell_engulf(frame(rows), 1)


def test_sell_ocl_four_candle_break():
    # C1 green, C2 green (open 1.10), C3 red closing above 1.10 (no break), C4 red closing below 1.10 (break).
    rows = [(1.09, 1.101, 1.089, 1.0995), (1.10, 1.106, 1.099, 1.105),
            (1.105, 1.108, 1.101, 1.102), (1.101, 1.103, 1.095, 1.098)]
    df = frame(rows)
    got = S.sell_ocl(df, 3)
    assert got["break"] == "4-candle"
    assert got["start"] == 0
    assert got["key_level"] == pytest.approx(1.102)           # key = C3 close
    lv = S.sell_ocl_levels(df, 3)
    assert lv["conservative_top"] == pytest.approx(1.10)      # C2 open


def test_four_candle_needs_c4_below_c2_open():
    rows = [(1.09, 1.101, 1.089, 1.0995), (1.10, 1.106, 1.099, 1.105),
            (1.105, 1.108, 1.101, 1.102), (1.101, 1.103, 1.095, 1.1005)]   # C4 closes above 1.10
    assert S.sell_ocl(frame(rows), 3) is None


def test_four_candle_is_not_used_when_c3_breaks():
    # C3 closes below C2's open: that is the 3-candle shape, so the 4-candle is not reported.
    rows = [(1.09, 1.101, 1.089, 1.0995), (1.10, 1.106, 1.099, 1.105),
            (1.105, 1.106, 1.095, 1.096), (1.094, 1.095, 1.090, 1.091)]
    got = S.sell_ocl(frame(rows), 3)
    assert got is None or got["break"] == "3-candle"


def test_mtf_sell_setup_is_three_candle_only():
    # The 4-candle sell shape is not an MTF setup (owner): ocl_fail_top / ocl_fail_bottom_level reject it.
    from algolab.framework.strategies.seq import patterns as P
    rows = [(1.09, 1.101, 1.089, 1.0995), (1.10, 1.106, 1.099, 1.105),
            (1.105, 1.108, 1.101, 1.102), (1.101, 1.103, 1.095, 1.098)]
    df = frame(rows)
    assert S.sell_ocl(df, 3) is not None                                    # LTF default still sees it
    assert S.sell_ocl(df, 3, S.SELL_MTF_BREAKS) is None                     # MTF: no 4-candle
    assert P.ocl_fail_top(df, 3) is None
    assert P.ocl_fail_bottom_level(df, 3) is None


def test_mtf_sell_setup_three_candle_is_still_an_mtf_setup():
    from algolab.framework.strategies.seq import patterns as P
    assert P.ocl_fail_top(frame(SELL_OCL), 2) is not None
