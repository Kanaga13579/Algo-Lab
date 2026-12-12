"""Audit 2026-12-12: expectancy in R, the expectancy entry gate, and the window setting shared by live and replay."""
import pytest

from algolab.framework.strategies.seq.strategies import SeqEngulfing
from algolab.framework.symbol import ForexSymbol
from algolab.live.framework_runner import apply_window_bars
from algolab.ops import journal


@pytest.fixture
def jdir(tmp_path, monkeypatch):
    monkeypatch.setattr(journal, "STATE_DIR", tmp_path)
    return tmp_path


def _trade(ticket, pnl, risk=100.0):
    journal.record_open(source="framework", strategy="s", symbol="EURUSD", side="BUY", ticket=ticket,
                        lots=0.1, entry=1.1, sl=1.09, tp=None, risk=risk, setup=f"g{ticket}")
    journal.record_close({"strategy": "s", "symbol": "EURUSD", "reason": "SL", "price": 1.09,
                          "ticket": ticket, "pnl": pnl})


def test_expectancy_is_mean_r_with_a_lower_bound_below_it(jdir):
    for t, pnl in enumerate([100, 100, -100, -100, 200], start=1):
        _trade(t, pnl)                         # R = +1, +1, -1, -1, +2
    st = journal.expectancy_stats()
    assert st["n"] == 5
    assert st["expectancy_r"] == pytest.approx(0.4)
    assert st["expectancy_lb_r"] < st["expectancy_r"]
    assert st["expectancy_lb_r"] == pytest.approx(-0.587, abs=0.01)
    assert st["profit_factor"] == pytest.approx(2.0)


def test_no_closed_trades_gives_no_expectancy(jdir):
    assert journal.expectancy_stats()["expectancy_r"] is None


def test_expectancy_gate_allows_a_positive_edge_and_blocks_a_negative_one(jdir):
    cfg = {"enabled": True, "mode": "expectancy", "min_trades": 5, "warmup_entries": 5, "window": 10,
           "min_expectancy_r": 0.0}
    for t in range(1, 6):
        _trade(t, 100)                          # five wins of +1 R
    assert journal.entry_gate(cfg)[0] is True
    for t in range(6, 11):
        _trade(t, -100)                         # five losses of -1 R: mean 0, lower bound negative
    ok, why = journal.entry_gate(cfg)
    assert ok is False and "expectancy gate" in why


def test_winrate_mode_is_still_available_and_unchanged(jdir):
    cfg = {"enabled": True, "min_trades": 5, "warmup_entries": 5, "window": 10, "min_lower_bound": 0.25}
    for t in range(1, 6):
        _trade(t, -100)
    ok, why = journal.entry_gate(cfg)          # all losses: win-rate lower bound is 0
    assert ok is False and "win-rate" in why


def test_window_bars_sets_seq_window_and_absent_keeps_default():
    strat = SeqEngulfing(ForexSymbol("EURUSD"))
    assert strat.count == 300
    apply_window_bars(strat, {"window_bars": 500})
    assert strat.count == 500
    apply_window_bars(strat, {})
    assert strat.count == 500                  # absent key: left as it was
    with pytest.raises(ValueError):
        apply_window_bars(strat, {"window_bars": 10})


def test_fingerprint_covers_window_and_entry_gate():
    from algolab.backtest import validate as v
    fw_top = v._fingerprint_payload(item=False)["framework"]
    assert "window_bars" in fw_top and "entry_gate" in fw_top
