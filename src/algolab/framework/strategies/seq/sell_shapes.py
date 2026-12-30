"""Sell-side shapes for the Opal Lab sell-fail strategies (Opal Lab Strategy Guide FINAL v3).

Pure functions on closed bars: no orders, no network, no file writes. NOT wired into the live seq path yet;
the sell-fail strategies still use the buy-shaped detectors in patterns.py until that step is approved.

Shapes (from the guide):
  Sell engulf: bar i-1 green, bar i red, bar i closes below the low of bar i-1, both bodies over 50 %.
  Sell OCL:    C1 green, C2 green, C3 red closing below C2's open. No body condition.
  Invalidation of a sell pattern: a green candle that closes above the pattern's highest high.
               For the engulf the green candle also needs a body over 50 %; for the OCL it does not.

Levels for the OCL fail (MTF):
  TOP:    single level = highest body top of C1..C3; conservative = C2 open.
  BOTTOM: single level = lowest body bottom of C1..C3 (the pattern to the invalidation range is checked
          at the confirm candle by the caller); treated as the conservative level.
Stop (guide step 8):
  Engulf fail: low of the candle one before the green candle.
  OCL top and bottom: lowest low from the pattern to the invalidation candle.
"""
from __future__ import annotations

from typing import Optional

import pandas as pd

from algolab.framework.strategies.seq.patterns import BODY_MIN, _arrays


def _body_over_half(o, h, l, c, i: int) -> bool:
    rng = h[i] - l[i]
    return bool(rng > 0 and abs(c[i] - o[i]) / rng > BODY_MIN)


def is_sell_engulf(df: pd.DataFrame, i: int) -> bool:
    """Bar i-1 green, bar i red, both bodies over 50 %, bar i closes below the low of bar i-1."""
    if i < 1 or i >= len(df):
        return False
    o, h, l, c = _arrays(df)
    return bool(c[i - 1] > o[i - 1] and c[i] < o[i]
                and _body_over_half(o, h, l, c, i - 1) and _body_over_half(o, h, l, c, i)
                and c[i] < l[i - 1])


SELL_LTF_BREAKS = ("3-candle", "4-candle")     # owner: LTF setups use the 3-candle and 4-candle breaks
SELL_MTF_BREAKS = ("3-candle",)                # owner: MTF setup uses the 3-candle break only


def sell_ocl(df: pd.DataFrame, last: int, breaks=SELL_LTF_BREAKS) -> Optional[dict]:
    """Sell OCL whose trigger candle is bar `last`. Mirror of the buy OCL (patterns.ocl_rrg), with the 5-candle break
    left out (owner: LTF and sell-fail setups use the 3-candle and 4-candle breaks only):
      3-candle: C1 green, C2 green, C3 red closing below C2's open (C3 = last). Key = C2 open.
      4-candle: C1 green, C2 green, C3 red not closing below C2's open, C4 = last red closing below C2's open.
                Key = C3 close.
    Returns {"break", "start", "pattern_len", "key_level"} or None. No body condition (guide D1)."""
    if last < 2 or last >= len(df):
        return None
    o, _, _, c = _arrays(df)

    def gg_r(a: int) -> bool:
        return bool(c[a] > o[a] and c[a + 1] > o[a + 1] and c[a + 2] < o[a + 2])

    a = last - 2                                            # 3-candle: C3 = last
    if "3-candle" in breaks and a >= 0 and gg_r(a) and c[last] < o[a + 1]:
        return {"break": "3-candle", "start": a, "pattern_len": 3, "key_level": float(o[a + 1])}
    a = last - 3                                            # 4-candle: C4 = last
    if "4-candle" in breaks and a >= 0 and gg_r(a) and not (c[a + 2] < o[a + 1]) and c[last] < o[a + 1]:
        return {"break": "4-candle", "start": a, "pattern_len": 3, "key_level": float(c[a + 2])}
    return None


def sell_ocl_levels(df: pd.DataFrame, last: int, breaks=SELL_LTF_BREAKS) -> Optional[dict]:
    """Levels of the sell OCL completed on `last` (C1..C3). None when there is no sell OCL there."""
    ocl = sell_ocl(df, last, breaks)
    if ocl is None:
        return None
    o, h, l, c = _arrays(df)
    a = ocl["start"]
    idx = range(a, a + 3)
    return {
        "break": ocl["break"],
        "start": a,
        "top_level": float(max(max(o[k], c[k]) for k in idx)),        # highest body top (TOP level)
        "bottom_level": float(min(min(o[k], c[k]) for k in idx)),     # lowest body bottom (BOTTOM level)
        "conservative_top": float(o[a + 1]),                          # C2 open (TOP conservative)
        "pattern_high": float(max(h[k] for k in idx)),
        "pattern_low": float(min(l[k] for k in idx)),
        "c1_low": float(l[a]),
    }


def invalidated(df: pd.DataFrame, k: int, pattern_high: float, engulf: bool) -> bool:
    """True when bar k is the invalidation: a green candle closing above the pattern high.
    For the engulf the candle also needs a body over 50 %. The OCL has no body condition."""
    if k < 0 or k >= len(df):
        return False
    o, h, l, c = _arrays(df)
    if not (c[k] > o[k] and c[k] > pattern_high):
        return False
    return _body_over_half(o, h, l, c, k) if engulf else True
