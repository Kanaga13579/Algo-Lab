"""SELL pattern mirror (plan rev 2, P3): every SELL pattern function equals its BUY counterpart on the reflected frame.

Reflection R(F): open' = K - open, close' = K - close, high' = K - low, low' = K - high. A green candle in F is a red
candle in R(F), so the SELL rule on F must match the BUY rule on R(F). Levels are reflected: level_SELL = K - level_BUY.
Coverage checks make sure each pattern actually fires, so the equality is not vacuous.
"""
from __future__ import annotations

import random

import numpy as np
import pandas as pd
import pytest

from algolab.framework.strategies.seq import patterns as P

K = 3.0


def _frame(seed: int, n: int = 60, big: bool = False) -> pd.DataFrame:
    """big=True: bodies much larger than the wicks, so the 50 % body rules and the fail confirms fire often."""
    rng = random.Random(seed)
    rows, px = [], 1.10
    for _ in range(n):
        o = px
        body = rng.uniform(-0.0012, 0.0012) if not big else rng.choice([-1, 1]) * rng.uniform(0.0008, 0.0015)
        c = o + body
        wick = rng.uniform(0.0002, 0.0008) if not big else rng.uniform(0.00001, 0.0001)
        hi, lo = max(o, c) + wick, min(o, c) - wick
        rows.append((o, hi, lo, c))
        px = c
    idx = pd.date_range("2026-01-01", periods=n, freq="min")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx)


def _reflect(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame({"open": K - df["open"], "high": K - df["low"], "low": K - df["high"],
                        "close": K - df["close"]}, index=df.index)
    return out


SEEDS = range(60)


@pytest.mark.parametrize("big", [False, True])
def test_engulf_mirror_matches_buy_on_reflected_frame(big):
    hits = 0
    for seed in SEEDS:
        f = _frame(seed, big=big)
        r = _reflect(f)
        for i in range(len(f)):
            s = P.is_green_red_engulf(f, i)
            assert s == P.is_red_green_engulf(r, i), (seed, i)
            hits += int(s)
    assert hits > 0


@pytest.mark.parametrize("ltf", [False, True])
def test_ocl_mirror_matches_buy_with_reflected_levels(ltf):
    hits = {"3-candle": 0, "4-candle": 0, "5-candle": 0}
    for seed in SEEDS:
        f = _frame(seed)
        r = _reflect(f)
        for last in range(len(f)):
            s = P.ocl_rrg_sell(f, last, ltf=ltf)
            b = P.ocl_rrg(r, last, ltf=ltf)
            assert (s is None) == (b is None), (seed, last)
            if s is None:
                continue
            assert s["break"] == b["break"] and s["trigger_index"] == b["trigger_index"]
            assert s["key_level"] == pytest.approx(K - b["key_level"], abs=1e-12)
            assert s["conservative"] == pytest.approx(K - b["conservative"], abs=1e-12)
            hits[s["break"]] += 1
    assert hits["3-candle"] > 0 and (hits["4-candle"] > 0 or hits["5-candle"] > 0 or not ltf)


def test_swing_mirror_matches_buy_with_reflected_level():
    hits = 0
    for seed in SEEDS:
        f = _frame(seed)
        r = _reflect(f)
        for i in range(len(f)):
            s = P._swing_pattern_sell_raw(f, i)
            b = P._swing_pattern_raw(r, i)
            assert (s is None) == (b is None), (seed, i)
            if s is None:
                continue
            assert s[0] == b[0]
            assert s[1] == pytest.approx(K - b[1], abs=1e-12)
            hits += 1
    assert hits > 0


@pytest.mark.parametrize("big", [False, True])
def test_fail_top_and_bottom_mirror_match_buy(big):
    top_hits = bottom_hits = 0
    for seed in SEEDS:
        f = _frame(seed, big=big)
        r = _reflect(f)
        for last in range(len(f)):
            s = P.ocl_fail_top_sell(f, last)
            b = P.ocl_fail_top(r, last)
            assert (s is None) == (b is None), ("top", seed, last)
            if s is not None:
                assert s["start"] == b["start"]
                assert s["level"] == pytest.approx(K - b["level"], abs=1e-12)
                assert s["conservative"] == pytest.approx(K - b["conservative"], abs=1e-12)
                top_hits += 1
            s = P.ocl_fail_bottom_sell_level(f, last)
            b = P.ocl_fail_bottom_level(r, last)
            assert (s is None) == (b is None), ("bottom", seed, last)
            if s is not None:
                assert s["start"] == b["start"]
                assert s["level"] == pytest.approx(K - b["level"], abs=1e-12)
                bottom_hits += 1
    assert top_hits > 0 or bottom_hits > 0
    if big:
        assert top_hits > 0 and bottom_hits > 0


def test_engulf_ltf_mirror_matches_buy():
    hits = 0
    for seed in SEEDS:
        f = _frame(seed)
        r = _reflect(f)
        for last in range(len(f)):
            s = P.engulf_ltf_sell(f, last)
            b = P.engulf_ltf(r, last)
            assert (s is None) == (b is None), (seed, last)
            if s is not None:
                assert s["key_level"] == pytest.approx(K - b["key_level"], abs=1e-12)
                assert s["conservative"] == pytest.approx(K - b["conservative"], abs=1e-12)
                hits += 1
    assert hits > 0


def test_fail_confirm_mirror_matches_buy():
    seen = set()
    for seed in SEEDS:
        f = _frame(seed)
        r = _reflect(f)
        for end in range(3, len(f) - 1, 3):
            for start in range(max(0, end - 3), end):
                s = P.fail_touch_from_sell(f, end, start)
                b = P.fail_touch_from(r, end, start)
                assert s == b, (seed, end, start)
                seen.add("none" if s is None else ("pending" if s == len(f) + 1 else "touch"))
    assert {"none", "touch"} <= seen


def test_sell_ltf_patterns_mirror_buy_candidates():
    total = 0
    for seed in SEEDS:
        f = _frame(seed)
        r = _reflect(f)
        for last in range(len(f)):
            s = [(x["break"], x["touch_from"]) for x in P.ltf_patterns_sell(f, last)]
            b = [(x["break"], x["touch_from"]) for x in P.ltf_patterns(r, last)]
            assert sorted(s) == sorted(b), (seed, last)
            total += len(s)
    assert total > 0


def test_sell_functions_never_fire_on_the_buy_frame_alone():
    """Sanity: a bullish-only frame (all green) must not fire any SELL rule."""
    idx = pd.date_range("2026-01-01", periods=12, freq="min")
    base = np.linspace(1.0, 1.2, 12)
    f = pd.DataFrame({"open": base, "high": base + 0.001, "low": base - 0.0001, "close": base + 0.0008}, index=idx)
    assert not any(P.is_green_red_engulf(f, i) for i in range(len(f)))
    assert P.ocl_rrg_sell(f, 11) is None


def test_fail_confirm_with_explicit_threshold_mirrors_main():
    """main's ltf_patterns confirms the sell-fail kinds with threshold = the pattern's confirm level. The SELL mirror
    must agree with main's fail_touch_from on the reflected frame, using the reflected threshold."""
    checked = 0
    for seed in SEEDS:
        f = _frame(seed, big=True)
        r = _reflect(f)
        for last in range(3, len(f)):
            fail = P.ocl_fail_top_sell(f, last)
            if fail is None:
                continue
            for end in range(last, min(last + 6, len(f) - 1)):
                s = P.fail_touch_from_sell(f, end, fail["start"], threshold=fail["confirm"])
                b = P.fail_touch_from(r, end, fail["start"], threshold=K - fail["confirm"])
                assert s == b, (seed, last, end)
                checked += 1
    assert checked > 0


def test_ltf_candidates_mirror_main_ltf_patterns_including_confirm_scan_off():
    for seed in SEEDS:
        f = _frame(seed, big=True)
        r = _reflect(f)
        for last in range(len(f)):
            for scan in (True, False):
                s = sorted((x["break"], x["touch_from"], x.get("confirm_pending", False))
                           for x in P.ltf_patterns_sell(f, last, confirm_scan=scan))
                b = sorted((x["break"], x["touch_from"], x.get("confirm_pending", False))
                           for x in P.ltf_patterns(r, last, confirm_scan=scan))
                assert s == b, (seed, last, scan)
