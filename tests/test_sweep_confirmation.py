"""Owner rule (2026-12-12, option A): a sweep (a wick under the swing low) is confirmed only if an OCL forms before a
candle closes under that low. That close voids the sweep. Invalidation of an OCL is a close under its low."""
import numpy as np
import pandas as pd

from algolab.framework.strategies.seq import cycle as C
from algolab.framework.strategies.seq import patterns as P


def _frame(n, seed):
    rng = np.random.default_rng(seed)
    close = 1.10 + np.cumsum(rng.normal(0, 0.0006, n))
    op = np.r_[close[0], close[:-1]] + rng.normal(0, 0.0004, n)
    hi = np.maximum(op, close) + np.abs(rng.normal(0, 0.0005, n))
    lo = np.minimum(op, close) - np.abs(rng.normal(0, 0.0005, n))
    return pd.DataFrame({"open": op, "high": hi, "low": lo, "close": close},
                        index=pd.date_range("2026-01-01", periods=n, freq="1h"))


def _case(seed):
    htf = _frame(220, seed)
    touch = htf.index[-8]
    got = C._first_sweep_after_raw(htf, touch)
    if got is None:
        return None
    i, k = got
    level = P.swing_pattern(htf, i)[1]
    closes = htf["close"].to_numpy(dtype=float)
    under = np.flatnonzero(closes[k:] < level)
    void = htf.index[k + int(under[0])] if under.size else None
    return htf, htf.index[k], void


def test_an_ocl_formed_after_the_voiding_close_does_not_confirm_the_sweep():
    checked = voided_by_close = 0
    for seed in range(200):
        case = _case(seed)
        if case is None:
            continue
        htf, start, void = case
        got = C.htf_stage(htf, start, None, void)              # the limit: the OCL must form before the void
        if got is not None and void is not None:
            assert got[0] < int(htf.index.get_loc(void))
        checked += 1
        voided_by_close += void is not None
    assert checked > 0 and voided_by_close > 0, "no stream had a sweep that was voided; the test would prove nothing"


def test_without_the_limit_a_late_ocl_would_have_confirmed_the_voided_sweep():
    late = 0
    for seed in range(200):
        case = _case(seed)
        if case is None:
            continue
        htf, start, void = case
        if void is None:
            continue
        free = C.htf_stage(htf, start, None)
        if free is not None and htf.index[free[0]] >= void:
            late += 1
    assert late > 0, "no late OCL in any stream; the limit would change nothing"
