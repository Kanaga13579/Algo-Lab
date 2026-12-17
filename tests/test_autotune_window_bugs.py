"""Autotune bug checks (2026-12-16). The search window is built with WARMUP bars before it, and the tuner's own rule is:
trades that open before the window proper are dropped (optimize/autotune.py docstring). The holdout does this; the
search path must too."""
import pandas as pd
import pytest

from algolab.framework import e2e
from algolab.optimize import autotune as AT
from test_autotune import dummy, fw_cfg  # noqa: F401  (fixture and config helper)


def _search_window(symbols=("EURUSD",)):
    return AT.window_data(list(symbols), ("M5", "M15", "H1"), (0.3, 0.6), AT.WARMUP, None,
                          allow_synthetic=True, synthetic_bars=4000, seed=7)


def test_search_trades_do_not_open_before_the_search_window(dummy):
    search = _search_window()
    assert search.start is not None and search.start > search.index[0]          # there really is warm-up
    res = AT.run_trades({"every": 20}, fw_cfg(20), "test_every", search)
    assert res is not None
    tr, _ = res
    assert tr.empty or (tr["entry_time"] >= search.start).all()


def test_search_and_holdout_use_the_same_rule(dummy):
    """The holdout already drops warm-up trades. With the search fixed, both windows give the same kind of trade set."""
    search = _search_window()
    hold = AT.window_data(["EURUSD"], ("M5", "M15", "H1"), (0.6, 1.0), AT.WARMUP, None,
                          allow_synthetic=True, synthetic_bars=4000, seed=7)
    r_s = AT.run_trades({"every": 20}, fw_cfg(20), "test_every", search)
    r_h = AT.run_trades({"every": 20}, fw_cfg(20), "test_every", hold, start=hold.start)
    assert r_s is not None and r_h is not None
    assert (r_s[0].empty or (r_s[0]["entry_time"] >= search.start).all())
    assert (r_h[0].empty or (r_h[0]["entry_time"] >= hold.start).all())


def test_unpinned_real_history_is_refused_before_any_data_is_read(monkeypatch):
    """The refusal (pinned window dates) must come before the history is loaded, not after."""
    cfg = {"window_dates": None, "allow_synthetic": False, "train_frac": 0.7, "sealed_frac": 0.1,
           "synthetic_bars": 100, "seed": 1, "strategy_type": "test_every", "n_trials": 1}
    monkeypatch.setattr(AT, "_cfg", lambda: cfg)
    monkeypatch.setattr(AT, "_load_fw", lambda: {"timeframe": "M5", "strategies": [
        {"type": "test_every", "enabled": False, "params": {}}]})

    def must_not_load(*a, **k):
        raise AssertionError("history was loaded before the refusal")

    monkeypatch.setattr(AT, "window_data", must_not_load)
    with pytest.raises(ValueError, match="pin window_dates"):
        AT.run_autotune()
    with pytest.raises(ValueError, match="pin window_dates"):
        AT.run_sealed_test()
