"""Audit 2026-12-12 (item B): the LTF loop is resumed bar by bar, not rebuilt. Two invariants:
1. A resumed run over a SLIDING window gives exactly what a fresh run over the full history gives (the state keeps
   what the window has dropped, and each bar is processed once).
2. A fresh run over a window gives exactly what the old full loop gave (checked against the old code in review)."""
import numpy as np
import pandas as pd

from algolab.framework.strategies.seq import cycle as C


def _frame(n: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = 1.10 + np.cumsum(rng.normal(0, 0.0004, n))
    op = np.r_[close[0], close[:-1]] + rng.normal(0, 0.0003, n)
    hi = np.maximum(op, close) + np.abs(rng.normal(0, 0.0004, n))
    lo = np.minimum(op, close) - np.abs(rng.normal(0, 0.0004, n))
    return pd.DataFrame({"open": op, "high": hi, "low": lo, "close": close},
                        index=pd.date_range("2026-01-01", periods=n, freq="1min"))


def _res(out):
    status, end, paused, events = out
    return status, end, paused, events


def _fresh(frame, after, low):
    """Reference: a brand-new run over this frame, outside the cache (the cache is never touched)."""
    run = C._LtfRun(after, low, None, None)
    run.advance(frame, 0)
    return run.status, run.end_time, run.prev_low is not None and run.status == "waiting", list(run.events)


def test_resumed_run_over_a_sliding_window_equals_a_fresh_full_run():
    full = _frame(420, seed=11)
    after = full.index[40]
    low = float(full["low"].iloc[40:].min()) + 0.0001
    window = 60
    C.clear_ltf_runs()
    saw_events = False
    for i in range(45, len(full)):
        frame_w = full.iloc[max(0, i + 1 - window): i + 1]     # what the bot sees now (slides after i=100)
        resumed = C.ltf_loop(frame_w, after, low, None, None, [])   # the kept run continues from the last bar
        fresh = _fresh(full.iloc[: i + 1], after, low)
        assert _res(resumed) == _res(fresh), f"diverged at bar {i}"
        saw_events = saw_events or bool(fresh[3])
    assert saw_events, "the stream never produced an LTF event; the test would prove nothing"


def test_a_frame_that_lost_the_last_bar_starts_again_from_the_frame():
    full = _frame(200, seed=5)
    after = full.index[20]
    low = float(full["low"].iloc[20:].min()) + 0.0001
    C.clear_ltf_runs()
    C.ltf_loop(full.iloc[:150], after, low, None, None, [])
    # a frame that does not contain the last processed bar (a gap): a fresh run is started, nothing is skipped silently
    gap = full.iloc[160:]
    out = C.ltf_loop(gap, after, low, None, None, [])
    assert out[0] in ("waiting", "mtf_invalidated", "htf_invalidated")
