"""Sequence engine for the seq_* strategies (plan 6.2).

Port of Algo-Pro owner_patterns.py `sequence()` (commit 32442ef), using the pattern rules in patterns.py.
Order of steps on closed bars of three timeframes:
  1. MTF setup (newest completed pattern for the kind), with its level.
  2. MTF touch of that level (fail kinds: only after the confirm candle).
  3. HTF sweep of a swing low after the touch (not required for ocl_bottom).
  4. LTF candidate pattern that completes after the sweep, whose key level is touched on the trigger bar.

Pure functions: no file, network or broker access.
"""
from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd

from algolab.framework.strategies.seq import patterns as P

FAIL_KINDS = {"egpattern_body", "ocl_top", "ocl_bottom"}
NO_SWEEP_KINDS = {"ocl_bottom"}
# Owner rule (2026-12-16): the sell-fail bottom has no aggressive phase. Its MTF level is conservative from the touch
# on, so the MTF conservative touch is the touch itself (cycle.mtf_cons_touch_time) and every OCL is a conservative one.
CONSERVATIVE_ONLY_KINDS = {"ocl_bottom"}
SETUP_KINDS = ("egpattern_open", "egpattern_body", "ocl_key", "ocl_top", "ocl_bottom")


def _arrays(df: pd.DataFrame):
    """Same arrays as before, from the identity-checked cache in patterns (rev 3.2: this helper was called 121k times
    per 1,000-bar replay and re-converted the whole frame each time)."""
    return P._arrays(df)


def _fail_pattern(mtf: pd.DataFrame, kind: str, end: int) -> Optional[dict]:
    """The sell-fail OCL that ends at `end` for the two OCL fail kinds (owner rule 2026-12-16)."""
    if kind == "ocl_top":
        return P.ocl_fail_top(mtf, end)
    return P.ocl_fail_bottom_level(mtf, end)


def setup_touch_from(mtf: pd.DataFrame, kind: str, end: int) -> Optional[int]:
    """First MTF bar whose range may touch the setup level. Non-fail kinds: the bar after the pattern.
    Fail kinds: the bar after the confirm candle. None when voided, or still pending.
    egpattern_body confirms above the pattern's highest high; the OCL fail kinds confirm above their own confirm level."""
    if kind not in FAIL_KINDS:
        return end + 1
    if kind == "egpattern_body":
        start, threshold = end - 1, None
    else:
        got = _fail_pattern(mtf, kind, end)
        if got is None:
            return None
        start, threshold = got["start"], got["confirm"]
    tf = P.fail_touch_from(mtf, end=end, start=start, threshold=threshold)
    if tf is None or tf >= len(mtf):
        return None
    return tf


def all_setups_scalar(mtf: pd.DataFrame, kind: str):
    """Reference implementation: every completed MTF setup, one bar at a time with the scalar pattern rules. Kept
    to test the vectorised all_setups against it (tests/test_seq_vector_patterns.py). Same output."""
    mo, _, _, mc = _arrays(mtf)
    n_m = len(mtf) - 1
    if kind in ("egpattern_open", "egpattern_body"):
        for j in range(n_m - 1, 0, -1):
            if not P.is_red_green_engulf(mtf, j):
                continue
            if kind == "egpattern_open":
                yield j, float(mo[j - 1])
            else:
                yield j, float(max(max(mo[j - 1], mc[j - 1]), max(mo[j], mc[j])))
        return
    if kind == "ocl_key":
        for m in range(n_m - 1, 1, -1):
            ocl = P.ocl_rrg(mtf, m)
            if ocl is not None:
                yield m, float(ocl["key_level"])
        return
    if kind in ("ocl_top", "ocl_bottom"):
        for m in range(n_m - 1, 1, -1):
            fail = P.ocl_fail_top(mtf, m) if kind == "ocl_top" else P.ocl_fail_bottom_level(mtf, m)
            if fail is not None:
                yield m, float(fail["level"])
        return
    raise ValueError(f"unknown setup kind {kind!r}")


def _candidates(mtf: pd.DataFrame, kind: str) -> list:
    """(end, level) of every completed MTF setup, newest first. Vectorised (2026-12-16): each pattern rule is a
    boolean mask over the whole frame, built from the same comparisons, in the same order and with the same
    arithmetic as the scalar rules in patterns.py, so the result is the same as all_setups_scalar."""
    o, h, l, c = _arrays(mtf)
    n = len(mtf)
    if n < 3:
        return []
    rng = h - l
    with np.errstate(divide="ignore", invalid="ignore"):
        body = np.abs(c - o) / rng
    bo = (rng > 0) & (body > P.BODY_MIN)                 # _body_over_half, for every bar
    red = c < o
    green = c > o
    if kind in ("egpattern_open", "egpattern_body"):
        # is_red_green_engulf(j) for j in 1..n-1; yielded for j in n_m-1 .. 1 (descending)
        ok = np.zeros(n, dtype=bool)
        j = np.arange(1, n)
        ok[1:] = (red[j - 1] & green[j] & bo[j - 1] & bo[j] & (c[j] > h[j - 1]))
        idx = np.flatnonzero(ok[: n - 1])[::-1]
        idx = idx[idx >= 1]
        if kind == "egpattern_open":
            return list(zip(idx.tolist(), o[idx - 1].astype(float).tolist()))
        lev = np.maximum(np.maximum(o[idx - 1], c[idx - 1]), np.maximum(o[idx], c[idx]))
        return list(zip(idx.tolist(), lev.astype(float).tolist()))
    # m runs over n_m-1 .. 2 (descending) for the OCL kinds
    m = np.arange(n)
    if kind == "ocl_key":
        ok3 = np.zeros(n, dtype=bool)
        ok4 = np.zeros(n, dtype=bool)
        mm = m[2:]
        ok3[2:] = (red[mm - 2] & red[mm - 1] & green[mm] & (c[mm] > o[mm - 1]))
        mm4 = m[3:]
        is_rrg4 = red[mm4 - 3] & red[mm4 - 2] & green[mm4 - 1]
        ok4[3:] = is_rrg4 & ~(c[mm4 - 1] > o[mm4 - 2]) & (c[mm4] > o[mm4 - 2])
        ok4 &= ~ok3
        # m = n_m-1 .. 2, descending. The 3-candle key wins over the 4-candle key on the same bar.
        ends = np.flatnonzero((ok3 | ok4)[2: n - 1])[::-1] + 2
        lev = np.where(ok3, np.concatenate(([0.0], o[:-1])), np.concatenate(([0.0], c[:-1])))
        return list(zip(ends.tolist(), lev[ends].astype(float).tolist()))
    if kind in ("ocl_top", "ocl_bottom"):
        out = []
        ok = np.zeros(n, dtype=bool)
        mm = m[2:]
        # shape (owner 2026-12-16): C1 green (a = m-2), C2 green (b = m-1), C3 red (m), C3 closes below C2's open
        shape = green[mm - 2] & green[mm - 1] & red[mm] & (c[mm] < o[mm - 1])
        if kind == "ocl_top":
            ok[2:] = shape & bo[mm - 1] & bo[mm]
            lev = np.maximum(np.maximum(o[mm - 1], c[mm - 1]), np.maximum(o[mm], c[mm]))
        else:
            ok[2:] = shape & bo[mm - 1] & bo[mm]
            lev = np.minimum(np.minimum(np.minimum(o[mm - 2], c[mm - 2]), np.minimum(o[mm - 1], c[mm - 1])),
                             np.minimum(o[mm], c[mm]))
        levels = np.full(n, np.nan)
        levels[2:] = lev
        ends = np.flatnonzero(ok[2: n - 1])[::-1] + 2   # m = n_m-1 .. 2, descending
        return list(zip(ends.tolist(), levels[ends].astype(float).tolist()))
    raise ValueError(f"unknown setup kind {kind!r}")


def all_setups(mtf: pd.DataFrame, kind: str):
    """Every completed MTF setup in the frame as (end_index, level), newest first (audit 2026-12-12: MTF setups
    stay live until they invalidate, so every one is needed, not only the newest)."""
    yield from _candidates(mtf, kind)


def newest_setup(mtf: pd.DataFrame, kind: str) -> Optional[tuple]:
    """Newest completed MTF setup as (end_index, level). The pattern needs a later bar, so the search
    starts one bar before the newest."""
    return next(all_setups(mtf, kind), None)


def mtf_conservative(mtf: pd.DataFrame, kind: str, end: int) -> Optional[float]:
    """Conservative level of the MTF setup that ends at candle `end` (rules section 4.1)."""
    mo, _, _, mc = _arrays(mtf)
    if kind in ("egpattern_open", "egpattern_body"):
        return float(min(mo[end - 1], mc[end - 1], mo[end], mc[end]))
    if kind == "ocl_top":
        return float(mo[end - 1])
    if kind == "ocl_key":
        ocl = P.ocl_rrg(mtf, end)                 # same definition as the HTF and LTF OCL: lowest body bottom
        return None if ocl is None else float(ocl["conservative"])
    if kind == "ocl_bottom":
        # Owner rule (2026-12-16): the conservative level is the lowest body bottom from C1 to the break candle,
        # the same price as the setup level (the kind is conservative only).
        got = P.ocl_fail_bottom_level(mtf, end)
        return None if got is None else float(got["conservative"])
    return None


def evaluate(kind: str, mtf: pd.DataFrame, htf: pd.DataFrame, ltf: pd.DataFrame, fresh: bool = True) -> Optional[dict]:
    """Sequence check on closed bars. Returns the entry and the time of each step, or None (fail closed).

    fresh=True: the trigger counts only when the touch is on the newest closed LTF bar; an older touch means
    the setup is already stale. kind is one of SETUP_KINDS."""
    if kind not in SETUP_KINDS:
        raise ValueError(f"unknown setup kind {kind!r}")
    if len(mtf) < 3 or len(htf) < 4 or len(ltf) < 4:
        return None
    setup = newest_setup(mtf, kind)
    if setup is None:
        return None
    end, level = setup
    conservative_level = mtf_conservative(mtf, kind, end)
    first_touch_bar = setup_touch_from(mtf, kind, end)
    if first_touch_bar is None:
        return None
    _, mh, ml, _ = _arrays(mtf)
    n_m = len(mtf) - 1
    touch = next((k for k in range(first_touch_bar, n_m + 1) if ml[k] <= level <= mh[k]), None)
    if touch is None:
        return None
    touch_time = mtf.index[touch]

    htf_low = None
    if kind in NO_SWEEP_KINDS:
        sweep_time = touch_time
    else:
        sweep = P.swing_low_sweep(htf, len(htf) - 1)
        if sweep is None or htf.index[sweep["sweep_index"]] < touch_time:
            return None
        sweep_time = htf.index[sweep["sweep_index"]]
        htf_low = sweep["swing_low"]

    _, lh, ll, _ = _arrays(ltf)
    n_l = len(ltf) - 1
    for m in range(n_l, 1, -1):
        if ltf.index[m] < sweep_time:
            break
        for pat in P.ltf_patterns(ltf, m):
            key = pat["key_level"]
            touches = [p for p in range(max(m + 1, pat["touch_from"]), n_l + 1) if ll[p] <= key <= lh[p]]
            if not touches:
                continue
            if fresh and touches[0] != n_l:
                continue
            return {
                "pattern_time": mtf.index[end],
                "touch_time": touch_time,
                "sweep_time": sweep_time,
                "htf_low": htf_low,
                "conservative": pat["conservative"] if kind == "ocl_key" else conservative_level,
                "ocl_time": ltf.index[m],
                "trigger_time": ltf.index[touches[0]],
                "entry": float(key),
                "level": float(level),
            }
    return None
