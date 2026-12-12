"""Refusals carry a reason. Owner rule (2026-12-12): one LTF OCL is live at a time, and the MTF conservative slots are
capped at 2 (the MTF level; the HTF level has 1)."""
import numpy as np
import pandas as pd

from algolab.framework.strategies.ladder import tree as T
from algolab.framework.strategies.seq import cycle as C


def _frame(n, seed, freq="1min"):
    rng = np.random.default_rng(seed)
    close = 1.10 + np.cumsum(rng.normal(0, 0.0004, n))
    op = np.r_[close[0], close[:-1]] + rng.normal(0, 0.0003, n)
    hi = np.maximum(op, close) + np.abs(rng.normal(0, 0.0004, n))
    lo = np.minimum(op, close) - np.abs(rng.normal(0, 0.0004, n))
    return pd.DataFrame({"open": op, "high": hi, "low": lo, "close": close},
                        index=pd.date_range("2026-01-01", periods=n, freq=freq))


def test_refusals_say_why():
    g = T.SlotGate(parent=0.02, aggressive_share=0.6)
    for _ in range(T.AGGRESSIVE_COUNT):
        assert g.on_new_ocl()[0] == T.AGGRESSIVE
    assert g.on_new_ocl() == (None, 0.0)
    assert g.last_refusal == "aggressive_slots_full_waiting"
    assert g.on_conservative_touch()
    assert g.on_new_ocl()[0] == T.CONSERVATIVE
    assert g.on_new_ocl()[0] == T.CONSERVATIVE
    assert g.on_new_ocl() == (None, 0.0)
    assert g.last_refusal == "conservative_slots_full"


def test_mtf_conservative_slots_are_capped_at_two():
    g = T.SlotGate(parent=0.02, aggressive_share=0.6)
    g.on_new_ocl()
    g.on_conservative_touch()
    stages = []
    for _ in range(6):
        stage, _ = g.on_new_ocl()
        if stage is None:
            break
        stages.append(stage)
    assert stages == [T.CONSERVATIVE, T.CONSERVATIVE]


def test_only_one_ltf_ocl_is_live_at_a_time_and_none_forms_while_one_is_live():
    saw_live = False
    for seed in range(40):
        full = _frame(260, seed)
        after = full.index[30]
        low = float(full["low"].iloc[30:].min()) + 0.0001
        run = C._LtfRun(after, low, None, None)
        for i in range(31, len(full)):
            n_formed = len([e for e in run.tree if e[0] == "ltf_ocl"])
            live_before = len(run.active)
            run.advance(full.iloc[: i + 1], i)
            assert len(run.active) <= 1
            if live_before:
                saw_live = True
                assert len([e for e in run.tree if e[0] == "ltf_ocl"]) == n_formed
    assert saw_live, "no stream had a live LTF OCL; the test would prove nothing"
