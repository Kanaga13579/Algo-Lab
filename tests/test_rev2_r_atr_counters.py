"""Plan rev 2 regression tests: R in the trade log, incremental ATR parity, and event-count reconciliation."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from algolab.backtest.engine import atr as pandas_atr
from algolab.framework import e2e
from algolab.framework.strategies.seq.strategies import AtrCache, _incremental_atr
from algolab.ops.risk_units import planned_risk_money, r_multiple


# ---- Phase 1: planned risk and R ----

def test_planned_risk_matches_definition():
    # 1.1000 entry, 1.0950 stop: 0.0050 move x 0.10 lots (10,000 units) = 50 USD
    assert planned_risk_money(1.1000, 1.0950, 0.10, 100000.0, 1.0) == pytest.approx(50.0)


def test_planned_risk_is_unsigned_and_none_on_unknown_input():
    assert planned_risk_money(1.0950, 1.1000, 0.10, 100000.0, 1.0) == pytest.approx(50.0)
    assert planned_risk_money(1.1, 1.0, 0.1, 100000.0, None) is None
    assert planned_risk_money(float("nan"), 1.0, 0.1, 100000.0, 1.0) is None


def test_r_multiple_is_pnl_over_risk_and_none_when_not_positive():
    assert r_multiple(-250.0, 500.0) == pytest.approx(-0.5)
    assert r_multiple(750.0, 500.0) == pytest.approx(1.5)
    assert r_multiple(10.0, None) is None
    assert r_multiple(10.0, 0.0) is None
    assert r_multiple(None, 500.0) is None


def test_every_replay_trade_has_r_consistent_with_its_risk():
    # Pin seq_ocl to its original M5/M15/M1 timeframes so this fixture does not follow later edits to framework.json.
    import json
    fw = json.loads((e2e.ROOT / "config" / "framework.json").read_text())
    for entry in fw["strategies"]:
        if entry["type"] == "seq_ocl":
            entry["params"].update({"htf": "M5", "mtf": "M15", "ltf": "M1"})
    rep = e2e.run_e2e(["EURUSD"], bars=600, seed=7, strategy_types=("seq_ocl",), prop_enabled=False,
                      framework_cfg=fw)
    trades = rep["trade_log"]
    assert trades, "fixture produced no trades; widen bars or seed"
    for t in trades:
        assert "risk" in t and "r" in t
        if t["risk"] is not None and t["risk"] > 0:
            assert t["r"] == pytest.approx(t["pnl"] / t["risk"])
        else:
            assert t["r"] is None


# ---- Phase 2: incremental ATR equals a full recompute ----

def _ohlc(n: int, seed: int = 3) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = 1.1 + np.cumsum(rng.normal(0, 0.0005, n))
    high = close + rng.uniform(0.0001, 0.0006, n)
    low = close - rng.uniform(0.0001, 0.0006, n)
    idx = pd.date_range("2026-01-01", periods=n, freq="h")
    return pd.DataFrame({"open": close, "high": high, "low": low, "close": close}, index=idx)


def test_incremental_atr_equals_full_recompute_at_every_step():
    df = _ohlc(120)
    n = 14
    cache = AtrCache()
    for end in range(n + 2, len(df) + 1):                 # the frame grows one closed bar at a time
        frame = df.iloc[:end]
        got = _incremental_atr(frame, cache, n)
        full = pandas_atr(frame, n).dropna()
        for t, v in full.items():
            assert got[t] == pytest.approx(v, rel=1e-12, abs=0.0)


def test_incremental_atr_skips_bars_without_full_history():
    df = _ohlc(20)
    cache = AtrCache()
    got = _incremental_atr(df.iloc[:5], cache, 14)        # fewer bars than the period: nothing cached
    assert got == {}
    assert cache.last is not None                         # cursor moved, values are NaN and not stored


# ---- Phase 4: event counts reconcile with signals ----

def test_event_counts_reconcile_for_every_strategy():
    rep = e2e.run_e2e(["EURUSD"], bars=600, seed=7, strategy_types=("seq_ocl",), prop_enabled=False)
    counts = rep["event_counts"]
    assert counts, "no strategy produced a counter row"
    for key, row in counts.items():
        assert row.get("bars_evaluated", 0) > 0, key
        signals = row.get("signals", 0)
        accounted = sum(row.get(k, 0) for k in ("executed", "duplicate", "refused", "order_error"))
        assert signals == accounted, (key, row)


# ---- Phase 5: gate funnel per strategy and refusal reasons ----

from algolab.framework.strategies.seq import funnel as _F  # noqa: E402


def test_scopes_add_up_to_overall_totals():
    with _F.collect() as fc:
        with _F.scope("a|0|EURUSD"):
            _F.hit("mtf_setup_ok")
            _F.unique_hit("htf_sweep_ok", "x1")
            _F.block("no_mtf_setup")
        with _F.scope("b|1|EURUSD"):
            _F.hit("mtf_setup_ok", 2)
        _F.hit("mtf_setup_ok")                       # outside any scope: overall only
    d = fc.as_dict()
    assert d["gates"]["mtf_setup_ok"] == 4
    by = d["by_scope"]
    assert by["a|0|EURUSD"]["gates"]["mtf_setup_ok"] == 1
    assert by["b|1|EURUSD"]["gates"]["mtf_setup_ok"] == 2
    assert by["a|0|EURUSD"]["gates"]["htf_sweep_ok"] == 1
    assert by["a|0|EURUSD"]["blocks"] == {"no_mtf_setup": 1}


def test_scope_is_noop_without_collector():
    with _F.scope("x"):
        _F.hit("mtf_setup_ok")                       # must not raise
    assert not _F.active()


def test_refusal_reasons_are_normalised_and_sum_to_refused():
    from algolab.framework.bot import _reason_key
    assert _reason_key("margin 12.3 exceeds 50% of free margin 2000.00") == \
        _reason_key("margin 15 exceeds 50% of free margin 3100.5")
    rep = e2e.run_e2e(["EURUSD"], bars=600, seed=7, strategy_types=("seq_ocl",), prop_enabled=False)
    for key, row in rep["event_counts"].items():
        reasons = sum(v for k, v in row.items() if k.startswith("refused:"))
        assert reasons == row.get("refused", 0), (key, row)


def test_e2e_report_has_funnel_with_one_scope_per_strategy():
    rep = e2e.run_e2e(["EURUSD"], bars=600, seed=7, strategy_types=("seq_ocl",), prop_enabled=False)
    f = rep["funnel"]
    assert f is not None and set(f["gates"]) >= {"bars_evaluated", "mtf_setup_ok", "orders_emitted"}
    assert set(f.get("by_scope", {})) == set(rep["event_counts"])


# ---- Plan rev 3: attribution by MTF level, HTF OCL and LTF touch ----

import json as _json  # noqa: E402
from algolab.framework import attribution as A  # noqa: E402


def _row(mtf, htf, ltf, pnl, r=None, reason="TP", ticket=None):
    return {"attr": {"mtf": mtf, "htf": htf, "ltf": ltf, "ltf_ocl": str(ticket), "leaf": None, "tier": None},
            "pnl": pnl, "r": r, "reason": reason, "ticket": ticket}


def test_summary_groups_ranks_and_counts_stopouts():
    rows = [_row("aggressive_1", "aggressive_2", "aggressive", 5.0, 1.0, "TP"),
            _row("aggressive_1", "aggressive_2", "aggressive", 4.0, 0.8, "TP"),
            _row("aggressive_1", "aggressive_2", "aggressive", -2.0, -0.4, "SL"),
            _row("conservative_1", "conservative_1", "conservative", -3.0, -0.6, "DISASTER"),
            {"attr": None, "pnl": 9.0, "r": 1.0, "reason": "TP"}]          # plain strategy: not grouped
    rep = A.summarize(rows, min_trades=3)
    assert rep["trades"] == 5 and rep["attributed"] == 4 and rep["unattributed"] == 1
    combo = rep["by_combo"]["aggressive_1 | aggressive_2 | aggressive"]
    assert combo["trades"] == 3 and combo["net"] == 7.0 and combo["stopouts"] == 1
    assert combo["win_pct"] == pytest.approx(66.7, abs=0.1)
    assert rep["best"][0]["combo"] == "aggressive_1 | aggressive_2 | aggressive"
    assert rep["best_htf"][0]["label"] == "aggressive_2"
    # the single-trade conservative group is below min_trades: not ranked, but still reported
    assert all(b["trades"] >= 3 for b in rep["best"])
    assert "conservative_1" in rep["by_mtf"]


def test_profit_factor_without_losses_is_a_flag_not_infinity():
    rep = A.summarize([_row("aggressive_1", "aggressive_1", "aggressive", 1.0) for _ in range(3)], min_trades=1)
    stats = rep["by_mtf"]["aggressive_1"]
    assert stats["pf"] is None and stats["pf_inf"] is True
    _json.dumps(rep, allow_nan=False)                 # must be strict JSON


def test_rows_from_journal_joins_open_attribution_to_close():
    journal_rows = [{"kind": "open", "ticket": 7, "attr": {"mtf": "aggressive_1", "htf": "aggressive_1",
                                                           "ltf": "aggressive"}},
                    {"kind": "close", "ticket": 7, "pnl": 3.0, "r": 0.5, "reason": "TP"},
                    {"kind": "close", "ticket": 8, "pnl": -1.0, "r": -0.2, "reason": "SL"}]
    rows = A.rows_from_journal(journal_rows)
    assert rows[0]["attr"]["htf"] == "aggressive_1" and rows[0]["pnl"] == 3.0
    assert rows[1]["attr"] is None                    # no open row: unattributed, not dropped


def test_replay_trades_carry_attribution_and_stopouts_reconcile():
    rep = e2e.run_e2e(["EURUSD"], bars=3000, seed=7, strategy_types=("seq_ocl",), prop_enabled=False)
    tr = rep["trade_attribution"]
    assert len(tr) == len(rep["trade_log"])
    assert all(t["attr"] is not None for t in tr), "every seq_ocl trade must carry its MTF / HTF / LTF attribution"
    a = rep["attribution"]
    assert a["attributed"] == a["trades"] == len(tr)
    for label in a["by_mtf"]:
        assert label.split("_")[0] in ("aggressive", "conservative")
    stop_total = sum(1 for t in tr if t["reason"] in A.STOP_REASONS)
    assert sum(s["stopouts"] for s in a["by_combo"].values()) == stop_total
    assert sum(s["trades"] for s in a["by_combo"].values()) == len(tr)


def test_funnel_reports_level_counters():
    rep = e2e.run_e2e(["EURUSD"], bars=3000, seed=7, strategy_types=("seq_ocl",), prop_enabled=False)
    subs = rep["funnel"]["substages"]
    assert any(k.startswith("ltf_") for k in subs), sorted(subs)
    assert any(k.startswith("htf_") and k[-1] in "123" for k in subs), sorted(subs)


def test_stop_table_names_the_htf_ocl_that_was_stopped():
    rows = [_row("aggressive_1", "aggressive_2", "aggressive", -2.0, -0.4, "SL"),
            _row("aggressive_1", "aggressive_2", "aggressive", 3.0, 0.8, "TP"),
            _row("aggressive_1", "aggressive_2", "aggressive", -1.0, -0.2, "DISASTER"),
            _row("aggressive_1", "aggressive_1", "aggressive", 1.0, 0.2, "TP")]
    rep = A.summarize(rows, min_trades=1)
    htf = {r["label"]: r for r in rep["stopouts"]["htf"]}
    assert htf["aggressive_2"]["SL"] == 1 and htf["aggressive_2"]["DISASTER"] == 1
    assert htf["aggressive_2"]["stopouts"] == 2 and htf["aggressive_2"]["trades"] == 3
    assert htf["aggressive_1"]["stopouts"] == 0
    text = "\n".join(A.format_lines(rep))
    assert "HTF OCL aggressive_2" in text and "stop-outs   2 of   3 trades" in text


# ---- Plan rev 3, audit recommendations ----

def test_fail_kinds_fetch_bars_and_are_gated_by_the_ladder_context():
    """Owner, 2026-12-15: the fail kinds are BUY setups. They fetch bars like the other seq kinds, and with no ladder
    context the funnel stops at the named gate (no_ladder), not at the old sell-path block."""
    import pandas as pd
    from algolab.framework.strategies.seq import funnel as FF
    from algolab.framework.strategies.seq.strategies import SeqOclSellFailTop
    st = SeqOclSellFailTop("EURUSD", htf="H1", mtf="M15", ltf="M5")
    assert st.needs_frames is True
    empty = pd.DataFrame(columns=["open", "high", "low", "close"], index=pd.DatetimeIndex([]))
    frames = {"H1": empty, "M15": empty, "M5": empty}
    with FF.collect() as fc:
        assert st.signal_frames(frames) is None
    d = fc.as_dict()
    assert d["gates"]["bars_evaluated"] == 1 and d["blocks"] == {"no_ladder": 1}


def test_stage_view_reconciles_for_every_strategy():
    rep = e2e.run_e2e(["EURUSD"], bars=600, seed=7, strategy_types=("seq_ocl",), prop_enabled=False)
    for key, st in rep["stages"].items():
        assert st["reached_gates"] == st["refused_by_gate"] + st["filled"] + st["order_error"], (key, st)
        assert st["signals"] == st["duplicate"] + st["reached_gates"], (key, st)
        assert sum(st["refusal_reasons"].values()) == st["refused_by_gate"], (key, st)


def test_scan_memo_returns_results_only_for_equal_content():
    import numpy as _np
    from algolab.framework.strategies.seq import cycle as CY
    CY.clear_scan_memo()
    base = _ohlc(60)
    r1 = CY._results_for(base)
    assert CY._results_for(base.copy()) is r1          # equal content: same memo entry
    changed = base.copy()
    changed.iloc[-1, changed.columns.get_loc("close")] += 0.0005
    assert CY._results_for(changed) is not r1          # a changed bar is new content
    CY.clear_scan_memo()


def test_seq_select_default_skips_no_order_kinds():
    from algolab.framework import seq_select as S
    assert set(S.NO_ORDER_TYPES) == {"seq_engulfing_fail", "seq_ocl_sell_fail_top", "seq_ocl_sell_fail_bottom"}
    assert not (set(S.DEFAULT_TYPES) & set(S.NO_ORDER_TYPES))
    assert set(S.DEFAULT_TYPES) | set(S.NO_ORDER_TYPES) == set(S.SEQ_TYPES)
