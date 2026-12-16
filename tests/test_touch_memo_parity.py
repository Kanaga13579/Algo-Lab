"""The incremental touch memo (cycle._setup_record) must give exactly the answers of the plain scan (2026-12-16).
Runs every setup kind over sliding windows of bars, once with the memo off and once with it on, and requires
identical touch lists at every step. The bars are synthetic random walks plus repeated copies of each kind's
fixture shape, so every kind has touched setups to compare."""
import numpy as np
import pandas as pd
import pytest

from algolab.framework import e2e
from algolab.framework.strategies.seq import cycle as C
from seq_fixtures import mtf_frame

KINDS = ("egpattern_open", "egpattern_body", "ocl_key", "ocl_top", "ocl_bottom")


def _series(seed):
    """Random walk bars (M15) followed by copies of every kind's fixture shape, one time-continuous frame."""
    rows = list(e2e.synthetic("EURUSD", 2400, seed, ("M5", "M15", "H1"))["M15"][["open", "high", "low", "close"]]
                .itertuples(index=False, name=None))
    for kind in KINDS:
        fx = mtf_frame(kind)[["open", "high", "low", "close"]].itertuples(index=False, name=None)
        block = list(fx)
        for _ in range(12):
            rows.extend(block)
    idx = pd.date_range("2026-01-05", periods=len(rows), freq="15min")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx)


def _sweep(df, size, memo_on):
    C._TOUCH_MEMO_ON = memo_on
    C.clear_scan_memo()
    try:
        out = {}
        for kind in KINDS:
            out[kind] = [C._mtf_touches_raw(kind, df.iloc[end - size:end]) for end in range(size, len(df) + 1)]
        return out
    finally:
        C._TOUCH_MEMO_ON = True


@pytest.mark.parametrize("seed", [3, 11])
def test_memo_matches_the_plain_scan_on_every_sliding_window(seed):
    df = _series(seed)
    plain = _sweep(df, 160, memo_on=False)
    memo = _sweep(df, 160, memo_on=True)
    assert memo == plain
    for kind in KINDS:                                       # every kind has touched setups to compare
        assert any(plain[kind]), kind


def test_memo_is_hit_and_entries_are_bounded():
    df = _series(5)
    C._TOUCH_MEMO_ON = True
    C.clear_scan_memo()
    scans = {"n": 0}
    real = C._scan

    def counted(*a, **k):
        scans["n"] += 1
        return real(*a, **k)

    C._scan = counted
    try:
        for end in range(160, len(df) + 1):
            for kind in KINDS:
                C._mtf_touches_raw(kind, df.iloc[end - 160:end])
    finally:
        C._scan = real
    plain_calls = 0
    for end in range(160, len(df) + 1):                      # how many scans the plain path would have needed
        for kind in KINDS:
            plain_calls += sum(1 for _ in C.Q.all_setups(df.iloc[end - 160:end], kind))
    assert scans["n"] < plain_calls / 2                       # the memo answers most of them without a scan
    assert len(C._TOUCH_MEMO) <= C._TOUCH_MEMO_KEYS_MAX
    assert all(len(v) <= C._TOUCH_MEMO_PER_KEY for v in C._TOUCH_MEMO.values())
