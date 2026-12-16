"""The seq scan memo (cycle._results_for) is keyed by the exact bytes of a frame's arrays and index (2026-12-16).
Equal content gives the same result dict; any change to one bar gives a new one; old entries are evicted."""
import numpy as np
import pandas as pd

from algolab.framework.strategies.seq import cycle as C


def _frame(close_last=1.1000, n=20):
    idx = pd.date_range("2026-01-05", periods=n, freq="15min")
    rng = np.random.default_rng(1)
    base = 1.1 + np.cumsum(rng.normal(0, 0.0005, n))
    df = pd.DataFrame({"open": base, "high": base + 0.001, "low": base - 0.001, "close": base}, index=idx)
    df.iloc[-1, df.columns.get_loc("close")] = close_last
    return df


def test_equal_content_returns_the_same_memo_dict():
    C.clear_scan_memo()
    a = C._results_for(_frame())
    b = C._results_for(_frame())                  # a new object with the same content
    assert a is b


def test_one_changed_bar_gives_a_new_memo_dict():
    C.clear_scan_memo()
    a = C._results_for(_frame(1.1000))
    b = C._results_for(_frame(1.1001))
    assert a is not b


def test_memo_is_bounded_and_evicts_the_least_recently_used():
    C.clear_scan_memo()
    first = C._results_for(_frame(1.0000))
    for i in range(1, C._SNAP_SLOTS + 2):
        C._results_for(_frame(1.0000 + i * 1e-5))
    assert len(C._SNAPS) <= C._SNAP_SLOTS
    assert C._results_for(_frame(1.0000)) is not first        # evicted, so recomputed
