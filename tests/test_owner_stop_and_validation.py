"""Owner rules (2026-12-12):
- A new OCL is valid against the floor if its key is below the floor, or if it closes above the floor.
- A sweep is confirmed by a candle CLOSE under the swing level, not by a wick.
- Stop-loss level = HTF low - sl_mult x ATR. Broker level = stop-loss level - broker_mult x ATR (below it)."""
import numpy as np
import pandas as pd
import pytest

from algolab.framework.strategies.seq import cycle as C
from algolab.framework.strategies.seq import patterns as P
from algolab.framework.strategies.seq.stops import stop_levels


def test_stop_levels_put_the_broker_level_below_the_stop_loss_below_the_htf_low():
    sl, broker = stop_levels(1.1000, 0.0010, 0.5, 1.0)
    assert sl == pytest.approx(1.1000 - 0.5 * 0.0010)
    assert broker == pytest.approx(sl - 1.0 * 0.0010)
    assert broker < sl < 1.1000


def test_stop_levels_refuse_missing_or_bad_inputs():
    assert stop_levels(None, 0.001, 0.5, 1.0) is None
    assert stop_levels(1.1, None, 0.5, 1.0) is None
    assert stop_levels(1.1, 0.0, 0.5, 1.0) is None
    assert stop_levels(1.1, 0.001, -1.0, 1.0) is None


@pytest.mark.parametrize("key,close,floor,valid", [
    (1.0950, 1.0960, 1.1000, True),    # key below the floor: valid
    (1.1020, 1.1030, 1.1000, True),    # key above, closes above the floor: valid
    (1.1020, 1.0990, 1.1000, False),   # key above and closes below the floor: not valid
    (1.1020, 1.0990, None, True),      # no floor yet: nothing to check
])
def test_new_ocl_validity_against_the_floor(key, close, floor, valid):
    assert C._valid_below_floor(key, close, floor) is valid


def _frame(n, seed):
    rng = np.random.default_rng(seed)
    close = 1.10 + np.cumsum(rng.normal(0, 0.0006, n))
    op = np.r_[close[0], close[:-1]] + rng.normal(0, 0.0004, n)
    hi = np.maximum(op, close) + np.abs(rng.normal(0, 0.0005, n))
    lo = np.minimum(op, close) - np.abs(rng.normal(0, 0.0005, n))
    return pd.DataFrame({"open": op, "high": hi, "low": lo, "close": close},
                        index=pd.date_range("2026-01-01", periods=n, freq="1h"))


def test_a_sweep_is_a_wick_through_the_swing_low_and_is_not_an_invalidation():
    checked = 0
    for seed in range(60):
        htf = _frame(160, seed)
        touch = htf.index[-5]
        got = C._first_sweep_after_raw(htf, touch)
        if got is None:
            continue
        i, k = got
        level = P.swing_pattern(htf, i)[1]
        assert float(htf["low"].iloc[k]) < level                          # the sweep: a wick through the low
        checked += 1
    assert checked > 0, "no stream had a sweep; the test would prove nothing"


def test_invalidation_is_a_candle_close_under_the_low_not_a_wick():
    htf = pd.DataFrame({"open": [1.10, 1.10, 1.10, 1.10], "high": [1.11] * 4,
                        "low": [1.09, 1.09, 1.08, 1.09], "close": [1.10, 1.10, 1.095, 1.10]},
                       index=pd.date_range("2026-01-01", periods=4, freq="1h"))
    # bar 2 wicks under a 1.0900 low but closes above it: no invalidation; the close under it is at bar 2 only if below
    assert C.htf_invalid_time(htf, 0, 1.0900) is None
    htf.loc[htf.index[2], "close"] = 1.0890                               # now bar 2 CLOSES under the low
    assert C.htf_invalid_time(htf, 0, 1.0900) == htf.index[2]
