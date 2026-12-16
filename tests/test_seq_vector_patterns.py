"""The vectorised all_setups must return exactly the scalar rules' answer (2026-12-16): same ends, same levels (exact
float equality), same order. Random walks, integer-grid prices (ties and zero-range bars) and every kind's fixture
shape are compared on many frames."""
import numpy as np
import pandas as pd
import pytest

from algolab.framework.strategies.seq import sequence as Q
from seq_fixtures import mtf_frame

KINDS = ("egpattern_open", "egpattern_body", "ocl_key", "ocl_top", "ocl_bottom")


def _frame(o, h, l, c):
    idx = pd.date_range("2026-01-05", periods=len(o), freq="15min")
    return pd.DataFrame({"open": o, "high": h, "low": l, "close": c}, index=idx)


def _random_walk(rng, n):
    base = 1.1 + np.cumsum(rng.normal(0, 0.0008, n))
    o = base + rng.normal(0, 0.0004, n)
    c = base + rng.normal(0, 0.0004, n)
    h = np.maximum(o, c) + np.abs(rng.normal(0, 0.0004, n))
    l = np.minimum(o, c) - np.abs(rng.normal(0, 0.0004, n))
    return o, h, l, c


def _grid(rng, n):
    """Integer-grid prices: many equal values, equal highs, zero-range bars and exact body ratios."""
    o = rng.integers(0, 6, n) * 0.001 + 1.1
    c = rng.integers(0, 6, n) * 0.001 + 1.1
    h = np.maximum(o, c) + rng.integers(0, 3, n) * 0.001
    l = np.minimum(o, c) - rng.integers(0, 3, n) * 0.001
    return o, h, l, c


def _check(df):
    for kind in KINDS:
        assert list(Q.all_setups(df, kind)) == list(Q.all_setups_scalar(df, kind)), kind


@pytest.mark.parametrize("seed", range(40))
def test_random_walk_frames_match_the_scalar_rules(seed):
    rng = np.random.default_rng(seed)
    _check(_frame(*_random_walk(rng, int(rng.integers(3, 160)))))


@pytest.mark.parametrize("seed", range(60))
def test_grid_frames_with_ties_and_zero_ranges_match(seed):
    rng = np.random.default_rng(1000 + seed)
    _check(_frame(*_grid(rng, int(rng.integers(3, 90)))))


@pytest.mark.parametrize("kind", KINDS)
def test_fixture_shapes_match(kind):
    df = mtf_frame(kind)
    _check(df)
    assert list(Q.all_setups(df, kind))                     # the shape really is found


def test_tiny_frames_match():
    rng = np.random.default_rng(7)
    for n in range(3, 7):
        _check(_frame(*_random_walk(rng, n)))
