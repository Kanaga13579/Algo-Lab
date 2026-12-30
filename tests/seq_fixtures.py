"""Shared multi-timeframe fixtures for the seq_* tests (see test_seq_sequence.py for the timeline)."""
import pandas as pd

T0 = pd.Timestamp("2026-01-05 00:00")

RED_A = (1.1000, 1.1050, 1.0890, 1.0900)
GREEN_B = (1.0890, 1.1080, 1.0880, 1.1060)
FILL_M = (1.1100, 1.1120, 1.1090, 1.1110)
C1 = (1.1000, 1.1010, 1.0940, 1.0950)
C2 = (1.0950, 1.0960, 1.0890, 1.0900)
C3 = (1.0900, 1.0990, 1.0895, 1.0970)


def mirror(row, axis=1.1000):
    """Price mirror of an (open, high, low, close) row: a buy shape becomes its sell shape."""
    o, h, l, c = row
    return (2 * axis - o, 2 * axis - l, 2 * axis - h, 2 * axis - c)


# Sell-side shapes (Opal Lab guide): mirrors of the buy shapes above.
SELL_C1, SELL_C2, SELL_C3 = mirror(C1), mirror(C2), mirror(C3)     # green, green, red closing below C2 open
SELL_ENG_GREEN, SELL_ENG_RED = mirror(RED_A), mirror(GREEN_B)      # green engulfed by a red candle


def frame(rows, minutes):
    idx = [T0 + pd.Timedelta(minutes=m) for m in minutes]
    return pd.DataFrame([{"open": o, "high": h, "low": l, "close": c} for o, h, l, c in rows], index=idx)


def mtf_frame(kind, touch_low_override=None):
    rows = [FILL_M] * 12
    if kind == "egpattern_open":
        rows[3], rows[4], rows[6] = RED_A, GREEN_B, (1.1010, 1.1020, 1.0995, 1.1015)
    elif kind == "egpattern_body":
        # Guide sell engulf: green (1.1000->1.1100), then red engulfing it (1.1110->1.0940). Mirror of the buy engulf.
        rows[3], rows[4] = SELL_ENG_GREEN, SELL_ENG_RED
        rows[5] = (1.1100, 1.1135, 1.1095, 1.1130)                 # confirm: green, closes above pattern high 1.1120
        rows[6] = (1.1125, 1.1130, 1.1105, 1.1110)                 # touches 1.1110 (highest body top)
    elif kind == "ocl_key":
        rows[3], rows[4], rows[5] = C1, C2, C3
        rows[6] = (1.0960, 1.0970, 1.0940, 1.0955)                 # touches 1.0950 (C2 open)
    elif kind == "ocl_top":
        rows[3], rows[4], rows[5] = SELL_C1, SELL_C2, SELL_C3      # guide sell OCL (green, green, red below C2 open)
        rows[6] = (1.1070, 1.1130, 1.1065, 1.1125)                 # green confirm, closes above pattern high 1.1110
        rows[7] = (1.1120, 1.1130, 1.1095, 1.1105)                 # touches 1.1100 (highest body top)
    elif kind == "ocl_bottom":
        rows[3], rows[4], rows[5] = SELL_C1, SELL_C2, SELL_C3
        rows[6] = (1.1070, 1.1130, 1.1065, 1.1125)
        rows[7] = (1.1020, 1.1030, 1.0995, 1.1010)                 # touches 1.1000 (lowest body bottom)
    if touch_low_override is not None:
        idx, row = touch_low_override
        rows[idx] = row
    return frame(rows, [15 * k for k in range(12)])


def htf_frame(sweep=True):
    rows = [RED_A, GREEN_B, (1.0930, 1.0940, 1.0850, 1.0880) if sweep else (1.0930, 1.0940, 1.0885, 1.0900),
            (1.0880, 1.0900, 1.0870, 1.0890)]
    return frame(rows, [60 * k for k in range(4)])


def ltf_frame(stale=False, no_engulf=False, kind="egpattern_open"):
    """LTF series. The setup kind decides the LTF pattern (guide: the LTF setup is an OCL pattern only):
    buy kinds -> buy OCL (C1 red, C2 red, C3 green above C2 open); sell-fail kinds -> sell OCL (green, green,
    red below C2 open, then a green confirm). Each has its key (C2 open) at 1.0960, touched on bar 29."""
    rows = [(1.0990, 1.1000, 1.0980, 1.0995)] * 30
    if not no_engulf:
        if kind in ("ocl_top", "ocl_bottom"):
            rows[24] = (1.0930, 1.0955, 1.0925, 1.0950)            # C1 green
            rows[25] = (1.0960, 1.0990, 1.0955, 1.0985)            # C2 green, open 1.0960 (key)
            rows[26] = (1.0985, 1.0990, 1.0940, 1.0945)            # C3 red, closes below 1.0960
            rows[27] = (1.0950, 1.1000, 1.0945, 1.0995)            # green confirm above pattern high 1.0990
        else:
            rows[24] = (1.1000, 1.1005, 1.0970, 1.0980)            # C1 red
            rows[25] = (1.0960, 1.0975, 1.0930, 1.0935)            # C2 red, open 1.0960 (key)
            rows[26] = (1.0930, 1.0990, 1.0925, 1.0985)            # C3 green, closes above 1.0960
    rows[28] = (1.0985, 1.1000, 1.0980, 1.0995) if not stale else (1.0985, 1.1000, 1.0950, 1.0995)
    rows[29] = (1.0990, 1.1000, 1.0950, 1.0970) if not stale else (1.0990, 1.1000, 1.0980, 1.0995)
    return frame(rows, [5 * k for k in range(30)])


KIND_CASES = [("egpattern_open", 1.0960), ("egpattern_body", 1.0960), ("ocl_key", 1.0960),
              ("ocl_top", 1.0960), ("ocl_bottom", 1.0960)]
