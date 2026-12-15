"""Regression (found 2026-12-15): the kept LTF run was keyed on the setup inputs only, not on the LTF bars, so a
different LTF frame under the same setup reused the previous frame's events. A kept run must be resumed only when the
frame still holds the bars it read. Results must not depend on what was computed before."""
import pandas as pd

from algolab.framework.strategies.seq import cycle as C
from test_seq_fail_buy_path import htf_buy_frame, ltf_buy_frame
from seq_fixtures import mtf_frame


def _events(ltf, kind="egpattern_body"):
    ev = C.run(kind, mtf_frame(kind), htf_buy_frame(), ltf)
    if ev is None:
        return None
    return [(e[0], e[1], e[-1]) for c in ev.cycles for e in c.events]


def test_a_different_ltf_frame_under_the_same_setup_is_not_served_the_old_run():
    fresh, stale = ltf_buy_frame(stale=False), ltf_buy_frame(stale=True)
    C.clear_ltf_runs()
    alone_stale = _events(stale)
    C.clear_ltf_runs()
    alone_fresh = _events(fresh)
    # the same setup, computed in the other order
    C.clear_ltf_runs()
    _events(fresh)
    assert _events(stale) == alone_stale
    C.clear_ltf_runs()
    _events(stale)
    assert _events(fresh) == alone_fresh


def test_the_same_frame_again_resumes_and_gives_the_same_events():
    frame = ltf_buy_frame(stale=True)
    C.clear_ltf_runs()
    first = _events(frame)
    assert _events(frame) == first
    assert _events(ltf_buy_frame(stale=True)) == first      # an equal frame, a new object


def test_a_longer_frame_extends_the_kept_run():
    base = ltf_buy_frame(stale=False)
    C.clear_ltf_runs()
    clean = _events(base)                                    # the full frame, computed from nothing
    C.clear_ltf_runs()
    _events(base.iloc[:-1])                                  # a run on one bar fewer
    assert _events(base) == clean                            # the longer frame must extend it to the same result
