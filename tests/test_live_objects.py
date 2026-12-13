"""Audit 2026-12-12: MTF setups and HTF OCLs stay live until they invalidate; an HTF or LTF OCL forms below the
level of the last invalidation (the floor), and the floor holds until the next invalidation."""
import numpy as np
import pandas as pd
import pytest

from algolab.framework.strategies.ladder import tree as T
from algolab.framework.strategies.seq import cycle as C


def _frame(n, seed, freq="5min"):
    rng = np.random.default_rng(seed)
    close = 1.10 + np.cumsum(rng.normal(0, 0.0005, n))
    op = np.r_[close[0], close[:-1]] + rng.normal(0, 0.0003, n)
    hi = np.maximum(op, close) + np.abs(rng.normal(0, 0.0004, n))
    lo = np.minimum(op, close) - np.abs(rng.normal(0, 0.0004, n))
    return pd.DataFrame({"open": op, "high": hi, "low": lo, "close": close},
                        index=pd.date_range("2026-01-01", periods=n, freq=freq))


# ---- planner: several live HTF OCLs, each with its own pool and LTF children -------------------------------------
def test_two_htf_ocls_live_at_once_and_each_ltf_draws_from_its_own_parent():
    ev = [("mtf_cons_touch", "M", 1),
          ("htf_ocl", "A", "M", 2), ("htf_ocl", "B", "M", 3),          # B forms while A is still live
          ("ltf_ocl", "x", "A", 4), ("ltf_ocl", "y", "B", 5),
          ("ltf_agg_touch", "x", 6), ("ltf_agg_touch", "y", 7)]
    out = T.plan(ev, 2.5)
    x = next(d for d in out if d.event[0] == "ltf_agg_touch" and d.event[1] == "x")
    y = next(d for d in out if d.event[0] == "ltf_agg_touch" and d.event[1] == "y")
    assert x.refused is None and y.refused is None           # both go live: neither replaced the other
    assert x.fraction > 0 and y.fraction > 0


def test_ltf_ocl_whose_htf_is_invalidated_is_refused():
    ev = [("htf_ocl", "A", "M", 1), ("htf_invalidated", "A", 2), ("ltf_ocl", "x", "A", 3)]
    out = T.plan(ev, 2.5)
    assert out[-1].refused == "no_open_htf_ocl"


def test_several_mtf_setups_share_the_allocation_and_each_gets_a_part():
    ev = [("htf_ocl", "A", "M1", 1), ("htf_ocl", "B", "M2", 2),
          ("htf_ocl", "C", "M3", 3), ("htf_ocl", "D", "M4", 4)]
    out = T.plan(ev, 2.5)
    granted = [d.fraction for d in out if d.refused is None and d.level == "mtf"]
    assert len(granted) == 4
    per_setup = 0.025 / 4 * T.DEFAULT_AGGRESSIVE_SHARE / T.AGGRESSIVE_COUNT   # each setup: its equal part, one slot
    assert granted == [pytest.approx(per_setup)] * 4
    assert sum(granted) <= 0.025 + 1e-9                       # shared, never more than the allocation


def test_a_single_mtf_setup_keeps_the_whole_allocation():
    out = T.plan([("htf_ocl", "A", "M1", 1)], 2.5)
    assert out[0].fraction == pytest.approx(0.025 * T.DEFAULT_AGGRESSIVE_SHARE / T.AGGRESSIVE_COUNT)


def test_the_legacy_event_shape_still_means_one_mtf_and_the_latest_htf():
    ev = [("htf_ocl", "A"), ("ltf_ocl", "x"), ("htf_ocl", "B"), ("ltf_ocl", "y")]
    out = T.plan(ev, 2.5)
    assert out[1].refused is None and out[3].refused is None


# ---- HTF: one live at a time per MTF setup, the next one below the invalidated level ----------------------------
def test_run_gives_one_live_htf_ocl_at_a_time_and_each_next_one_is_below_the_last_invalidation():
    seen_chain = False
    for seed in range(60):
        mtf = _frame(120, seed, freq="15min")
        htf = _frame(400, seed, freq="1h")
        ltf = _frame(3000, seed, freq="1min")
        ev = C.run("ocl_key", mtf, htf, ltf)
        if ev is None:
            continue
        by_mtf = {}
        for c in ev.cycles:
            by_mtf.setdefault(c.mtf_id, []).append(c)
        for cycles in by_mtf.values():
            for prev, nxt in zip(cycles, cycles[1:]):
                seen_chain = True
                # the next HTF OCL forms after the previous one and below its low (the floor). Its invalidation is
                # only in the events when it happens before the MTF setup's own invalidation (events are cut there).
                assert nxt.htf_key_time > prev.htf_key_time      # the floor rule itself: test_owner_stop_and_validation
                prev_inval = [e[-1] for e in ev.tree_events if e[0] == "htf_invalidated" and e[1] == prev.htf_id]
                if prev_inval:
                    assert nxt.htf_key_time >= prev_inval[0]
    assert seen_chain, "no stream produced two HTF OCLs in one MTF setup; the test would prove nothing"


# ---- LTF: a new OCL forms below the last invalidated level (item 6) ---------------------------------------------
def test_new_ltf_ocl_forms_below_the_last_invalidated_low_until_the_next_invalidation():
    checked = 0
    for seed in range(40):
        full = _frame(260, seed, freq="1min")
        after = full.index[30]
        low = float(full["low"].iloc[30:].min()) + 0.0001
        run = C._LtfRun(after, low, None, None)
        for i in range(31, len(full)):
            before = {id(p) for p in run.pending} | {id(p) for p in run.active}
            run.advance(full.iloc[: i + 1], i)
            new = [p for p in run.pending if id(p) not in before]
            if run.prev_low is not None:
                for p in new:
                    # owner, 2026-12-12: valid below the floor, or above it when the formation bar closes above it
                    assert C._valid_below_floor(p["agg"], float(full["close"].iloc[i]), run.prev_low), (seed, i)
                    checked += 1
    assert checked > 0, "no LTF OCL formed under a floor; the test would prove nothing"
