"""The LTF loop resumes a kept run from its last bar (cycle._ltf_run). Its answer on every sliding window must equal a
fresh run on that window (2026-12-16): same status, end time, pause flag, events and tree events."""
import numpy as np
import pandas as pd
import pytest

from algolab.framework import e2e
from algolab.framework.strategies.seq import cycle as C


def _ltf(seed, n=420):
    return e2e.synthetic("EURUSD", n, seed, ("M1", "M5", "M15"))["M1"]


def _call(window, after, htf_low, htf_inval, mtf_inval):
    tree = []
    status, end, paused, events = C.ltf_loop(window, after, htf_low, htf_inval, mtf_inval, tree)
    return status, end, paused, events, tree


@pytest.mark.parametrize("seed", [2, 9])
@pytest.mark.parametrize("htf_low", [1.05, 1.10])
def test_resumed_loop_matches_a_fresh_run_on_growing_history(seed, htf_low):
    """The kept run resumes from its last bar. On a frame that only grows (every bar of the history is still there),
    the resumed answer must equal a fresh run's answer at every step."""
    ltf = _ltf(seed)
    after = ltf.index[100]
    C.clear_ltf_runs()
    mismatches = 0
    events = 0
    for end in range(120, len(ltf) + 1):
        window = ltf.iloc[:end]
        resumed = _call(window, after, htf_low, None, None)
        C.clear_ltf_runs()
        fresh = _call(window, after, htf_low, None, None)
        mismatches += resumed != fresh
        events += len(fresh[3])
    assert mismatches == 0
    assert events > 0                                    # the loop really produced events to compare


@pytest.mark.xfail(strict=True, reason="known gap (2026-12-16): the kept run keeps history older than the 300-bar "
                                       "window, a fresh run after a restart does not. Needs a design decision.")
def test_sliding_window_resume_equals_a_fresh_run():
    ltf = _ltf(2)
    size = 300
    after = ltf.index[size // 3]
    C.clear_ltf_runs()
    for end in range(size, len(ltf) + 1, 7):
        window = ltf.iloc[end - size:end]
        resumed = _call(window, after, 1.05, None, None)
        C.clear_ltf_runs()
        assert resumed == _call(window, after, 1.05, None, None)


def test_position_lookup_matches_get_indexer():
    idx = pd.date_range("2026-01-05", periods=500, freq="min")
    rng = np.random.default_rng(4)
    for _ in range(200):
        pos = int(rng.integers(0, len(idx)))
        t = idx[pos]
        ns = idx.asi8
        k = int(np.searchsorted(ns, t.value, side="left"))
        got = k if (k < len(ns) and ns[k] == t.value) else -1
        assert got == int(idx.get_indexer([t])[0])
    t_missing = idx[10] + pd.Timedelta(seconds=30)
    ns = idx.asi8
    k = int(np.searchsorted(ns, t_missing.value, side="left"))
    assert (k if (k < len(ns) and ns[k] == t_missing.value) else -1) == int(idx.get_indexer([t_missing])[0]) == -1


@pytest.mark.xfail(strict=True, reason="known gap (2026-12-16): when the kept run is called only every 5th bar, "
                                       "it advances several bars at once and can differ from a fresh run on the same "
                                       "frame (seed 2, htf_low 1.05). The pending fail-pattern delay is set from the "
                                       "frame length at the time. Needs a design decision.")
def test_skipped_cycles_give_the_same_answer_as_a_fresh_run():
    ltf = _ltf(2, n=600)
    after = ltf.index[100]
    C.clear_ltf_runs()
    mismatches = 0
    for end in range(120, len(ltf) + 1, 5):                    # cycles skipped: five bars per call
        window = ltf.iloc[:end]
        resumed = _call(window, after, 1.05, None, None)
        C.clear_ltf_runs()
        mismatches += resumed != _call(window, after, 1.05, None, None)
    assert mismatches == 0
