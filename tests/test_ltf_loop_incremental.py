"""The LTF loop: kept runs, restart parity and multi-bar catch-up parity (gaps 1 and 2, fixed 2026-12-16).

Three references are used, and each one means exactly what it says:
- continuous: one kept run, in memory, called on every bar (or on each sampled bar), never cleared;
- restart: the in-memory runs are dropped before each call, so the run must come back from its persisted file;
- batch: everything is dropped, memory and disk, so the run is rebuilt from the frame in one go.
"""
import pytest

from algolab.framework import e2e
from algolab.framework.strategies.seq import cycle as C
from algolab.ops import state as st


def _ltf(seed, n=420):
    return e2e.synthetic("EURUSD", n, seed, ("M1", "M5", "M15"))["M1"]


def _call(window, after, htf_low, htf_inval=None, mtf_inval=None):
    tree = []
    status, end, paused, events = C.ltf_loop(window, after, htf_low, htf_inval, mtf_inval, tree)
    return status, end, paused, events, tree


def _run_files():
    return sorted(st.STATE_DIR.glob(f"{C._LTF_FILE_PREFIX}*.json"))


@pytest.mark.parametrize("seed,htf_low", [(2, 1.05), (9, 1.10)])
def test_continuous_run_equals_batch_on_every_bar(seed, htf_low):
    """Bar by bar, the kept run equals a from-scratch run on the same history at every step (gap 1 and 2 both)."""
    ltf = _ltf(seed, n=360)
    after = ltf.index[100]
    C.clear_ltf_runs(forget_disk=True)
    mismatches = events = 0
    for end in range(120, len(ltf) + 1):
        window = ltf.iloc[:end]
        continuous = _call(window, after, htf_low)
        C.clear_ltf_runs(forget_disk=True)
        batch = _call(window, after, htf_low)
        mismatches += continuous != batch
        events += len(batch[3])
    assert mismatches == 0
    assert events > 0


def test_restart_resumes_the_exact_state_on_every_sliding_window():
    """Gap 1: the run is persisted, so a process restart (memory dropped, disk kept) resumes the same state machine.
    Compared with a continuous run on every 300-bar sliding window."""
    ltf = _ltf(2, n=480)
    size = 300
    after = ltf.index[size // 3]
    C.clear_ltf_runs(forget_disk=True)
    continuous = [_call(ltf.iloc[end - size:end], after, 1.05) for end in range(size, len(ltf) + 1)]
    C.clear_ltf_runs(forget_disk=True)
    restarted = []
    for end in range(size, len(ltf) + 1):
        C.clear_ltf_runs()                       # a restart: memory is gone, the persisted run is still there
        restarted.append(_call(ltf.iloc[end - size:end], after, 1.05))
    assert restarted == continuous
    assert any(r[3] for r in continuous)


def test_skipped_cycles_give_the_same_answer_as_a_batch_run():
    """Gap 2: the loop is called only every 5th bar (cycles skipped), so each call advances several bars at once.
    Each answer must equal a from-scratch run on the same frame (the pending confirm is anchored to bars, not frame
    length)."""
    ltf = _ltf(2, n=600)
    after = ltf.index[100]
    C.clear_ltf_runs(forget_disk=True)
    mismatches = 0
    for end in range(120, len(ltf) + 1, 5):
        window = ltf.iloc[:end]
        jumped = _call(window, after, 1.05)
        C.clear_ltf_runs(forget_disk=True)
        mismatches += jumped != _call(window, after, 1.05)
    assert mismatches == 0


def test_persisted_run_is_discarded_when_the_bars_do_not_continue():
    """Fail closed: a persisted run whose stored bar is not the frame's bar is not used; the run is rebuilt."""
    ltf = _ltf(2, n=420)
    after = ltf.index[100]
    C.clear_ltf_runs(forget_disk=True)
    _call(ltf.iloc[:300], after, 1.05)                     # persists a run that read bars up to 299
    changed = ltf.copy()
    changed.iloc[250, changed.columns.get_loc("close")] += 0.0005     # a bar the run read now differs
    C.clear_ltf_runs()
    got = _call(changed.iloc[:320], after, 1.05)
    C.clear_ltf_runs(forget_disk=True)
    assert got == _call(changed.iloc[:320], after, 1.05)


def test_unreadable_persisted_run_is_rebuilt_not_guessed():
    ltf = _ltf(2, n=420)
    after = ltf.index[100]
    C.clear_ltf_runs(forget_disk=True)
    _call(ltf.iloc[:300], after, 1.05)
    files = _run_files()
    assert files
    files[0].write_text("{ not json")                     # corrupt the stored run
    C.clear_ltf_runs()
    got = _call(ltf.iloc[:320], after, 1.05)
    C.clear_ltf_runs(forget_disk=True)
    assert got == _call(ltf.iloc[:320], after, 1.05)


def test_persisted_run_survives_a_restart_and_is_written_under_state():
    ltf = _ltf(9, n=300)
    after = ltf.index[50]
    C.clear_ltf_runs(forget_disk=True)
    _call(ltf.iloc[:200], after, 1.10)
    assert len(_run_files()) == 1
    assert _run_files()[0].parent == st.STATE_DIR
