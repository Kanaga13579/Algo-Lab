"""Audit 2026-12-12: refusals carry a reason; conservative draws stay pool-limited (owner design); several LTF OCLs
are live together until each one invalidates."""
import numpy as np
import pandas as pd

from algolab.framework.strategies.ladder import tree as T
from algolab.framework.strategies.seq import cycle as C


def _frame(n, seed):
    rng = np.random.default_rng(seed)
    close = 1.10 + np.cumsum(rng.normal(0, 0.0004, n))
    op = np.r_[close[0], close[:-1]] + rng.normal(0, 0.0003, n)
    hi = np.maximum(op, close) + np.abs(rng.normal(0, 0.0004, n))
    lo = np.minimum(op, close) - np.abs(rng.normal(0, 0.0004, n))
    return pd.DataFrame({"open": op, "high": hi, "low": lo, "close": close},
                        index=pd.date_range("2026-01-01", periods=n, freq="1min"))


def test_refusals_say_why():
    g = T.SlotGate(parent=0.02, aggressive_share=0.6)
    for _ in range(T.AGGRESSIVE_COUNT):
        assert g.on_new_ocl()[0] == T.AGGRESSIVE
    assert g.on_new_ocl() == (None, 0.0)
    assert g.last_refusal == "aggressive_slots_full_waiting"
    g.on_conservative_touch()
    while g.pool_left > T.EPS:
        g.on_new_ocl()
    assert g.on_new_ocl() == (None, 0.0)
    assert g.last_refusal == "pool_empty"


def test_conservative_draws_are_pool_limited_not_capped_at_two():
    # a touch after only one aggressive OCL passes the unused aggressive budget down: the pool gives more than 2 slots
    g = T.SlotGate(parent=0.02, aggressive_share=0.6)
    g.on_new_ocl()
    g.on_conservative_touch()
    stages = []
    for _ in range(6):
        stage, _ = g.on_new_ocl()
        if stage is None:
            break
        stages.append(stage)
    assert stages.count(T.CONSERVATIVE) > 2


def _streams(n_seeds, n_bars):
    for seed in range(n_seeds):
        full = _frame(n_bars, seed)
        after = full.index[30]
        low = float(full["low"].iloc[30:].min()) + 0.0001
        yield full, after, low


def test_several_ltf_ocls_are_live_at_once_until_each_invalidates():
    saw_two_live = False
    for full, after, low in _streams(40, 260):
        run = C._LtfRun(after, low, None, None)
        for i in range(31, len(full)):
            run.advance(full.iloc[: i + 1], i)              # one new bar each time (resumed)
            if len(run.active) >= 2:
                saw_two_live = True
        # every touched OCL ends invalidated only by its own low: no OCL is dropped by another's invalidation
        touched = {e[1] for e in run.tree if e[0] == "ltf_agg_touch"}
        invalid = {e[1] for e in run.tree if e[0] == "ltf_invalidated"}
        assert touched >= invalid
    assert saw_two_live, "no stream had two live LTF OCLs; the test would prove nothing"


def test_an_ltf_ocl_formed_while_another_is_live_is_kept():
    # the old loop stopped looking for new OCLs while one was live; the new loop keeps them
    for full, after, low in _streams(40, 260):
        run = C._LtfRun(after, low, None, None)
        formed_while_live = 0
        for i in range(31, len(full)):
            live_before = len(run.active)
            n_before = len([e for e in run.tree if e[0] == "ltf_ocl"])
            run.advance(full.iloc[: i + 1], i)
            n_after = len([e for e in run.tree if e[0] == "ltf_ocl"])
            if live_before and n_after > n_before:
                formed_while_live += 1
        if formed_while_live:
            return
    raise AssertionError("no stream formed an LTF OCL while another was live")
