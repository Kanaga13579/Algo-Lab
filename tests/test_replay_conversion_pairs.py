"""Replay USD conversion pairs: crosses (EURGBP, EURJPY, GBPJPY) get their conversion pair (GBPUSD, USDJPY) loaded as
data automatically, without the pair being traded. Without it, the replay fails closed on P&L conversion."""
import pytest

from algolab.framework.e2e import build_window
from algolab.framework.replay import SimBroker, conversion_symbols
from algolab.live.adapter import AdapterError


def test_crosses_need_gbpusd_and_usdjpy_once_each():
    assert conversion_symbols(["EURGBP", "EURJPY", "GBPJPY"]) == ["GBPUSD", "USDJPY"]


def test_a_conversion_pair_already_listed_is_not_added_again():
    assert conversion_symbols(["EURGBP", "GBPUSD"]) == []
    assert conversion_symbols(["USDJPY", "EURJPY"]) == []


def test_usd_quoted_pairs_need_no_conversion():
    assert conversion_symbols(["EURUSD", "GBPUSD", "AUDUSD"]) == []


def test_unknown_quote_currency_fails_closed():
    with pytest.raises(AdapterError, match="no USD conversion for quote SEK"):
        conversion_symbols(["EURSEK"])


def test_window_loads_the_conversion_pair_and_the_cross_converts_through_it():
    w = build_window(["EURJPY"], bars=400, seed=7, data_dir=None, tfs=("M5",))
    assert set(w.per) == {"EURJPY", "USDJPY"}          # the pair is loaded as data
    spreads = {"EURJPY": 0.0, "USDJPY": 0.0}
    sim = SimBroker(w.per, w.index, spreads, 10000.0, ltf="M5")
    sim.set_index(0)
    usdjpy_mid = sim._mid("USDJPY")
    assert sim.rate("EURJPY") == pytest.approx(1.0 / usdjpy_mid)   # JPY quote -> USD via USDJPY
    assert sim.rate("USDJPY") == pytest.approx(1.0 / usdjpy_mid)   # USDJPY itself converts the same way

