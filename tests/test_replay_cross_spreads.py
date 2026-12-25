"""Bug B (2026-12-24): crosses (EURGBP, EURJPY, GBPJPY) need the spreads of their USD conversion pairs. Before the fix
tick('USDGBP') or tick('USDJPY') raised a raw KeyError. Missing data now raises AdapterError, the type sizing expects."""
import pandas as pd
import pytest

from algolab.framework.e2e import cost_model, run_e2e
from algolab.framework.replay import SimBroker
from algolab.live.adapter import AdapterError


def _bars(price):
    idx = pd.date_range("2025-09-24 06:00", periods=6, freq="5min")
    return pd.DataFrame({"open": price, "high": price + 0.0005, "low": price - 0.0005, "close": price}, index=idx), idx


@pytest.mark.parametrize("cross, conversion", [("EURGBP", "GBPUSD"), ("EURJPY", "USDJPY"), ("GBPJPY", "USDJPY")])
def test_cross_spreads_include_its_usd_conversion_pair(cross, conversion):
    spreads, _ = cost_model([cross])
    assert cross in spreads and conversion in spreads


def test_tick_on_a_conversion_pair_uses_its_spread_for_a_cross():
    spreads, comm = cost_model(["EURGBP"])
    gbp, idx = _bars(1.27)
    eur, _ = _bars(1.16)
    data = {"EURGBP": {"M5": eur}, "GBPUSD": {"M5": gbp}}
    sim = SimBroker(data, idx, spreads, 100000.0, ltf="M5", commission_per_lot=comm)
    sim.set_index(0)
    q = sim.tick("GBPUSD")
    assert q["ask"] - q["bid"] == pytest.approx(spreads["GBPUSD"])   # the conversion pair's own spread
    assert sim.rate("EURGBP") == pytest.approx(1.27, abs=1e-3)         # P&L converts through GBPUSD


def test_tick_on_a_pair_with_no_loaded_data_raises_adapter_error_not_keyerror():
    spreads, comm = cost_model(["EURGBP"])
    gbp, idx = _bars(1.27)
    eur, _ = _bars(1.16)
    sim = SimBroker({"EURGBP": {"M5": eur}, "GBPUSD": {"M5": gbp}}, idx, spreads, 100000.0, ltf="M5",
                    commission_per_lot=comm)
    sim.set_index(0)
    with pytest.raises(AdapterError):
        sim.tick("USDGBP")                                             # the inverse pair is not loaded: no quote


def test_simbroker_refuses_to_start_when_a_loaded_symbol_has_no_spread():
    gbp, idx = _bars(1.27)
    eur, _ = _bars(1.16)
    with pytest.raises(ValueError, match="no spread"):
        SimBroker({"EURGBP": {"M5": eur}, "GBPUSD": {"M5": gbp}}, idx, {"EURGBP": 0.00012}, 100000.0, ltf="M5")


def test_cross_replay_runs_on_synthetic_data_without_a_keyerror():
    rep = run_e2e(["EURGBP"], bars=400, seed=7, prop_enabled=False, strategy_types=("seq_ocl",))
    assert "trades" in rep
