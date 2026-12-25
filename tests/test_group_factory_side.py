"""Bug A (2026-12-24): make_group_factory dropped the record's side, so a SELL ladder group was built as BUY. It ran BUY
stop rules and closed at the bid. These tests go through the factory (not a directly built PositionGroup)."""
import asyncio

import pandas as pd
import pytest

from algolab.framework.bot import Bot
from algolab.framework.replay import SimBroker
from algolab.live.adapter import AdapterError
from algolab.live.framework_runner import make_group_factory


def _rec(side, group_id="g-sell"):
    # tier "conservative" -> trail exit, so no target_rr is needed.
    return {"group_id": group_id, "ladder": True, "symbol": "EURUSD", "htf_low": 1.1200, "ltf": "M5",
            "atr_period": 14, "tier": "conservative", "htf": "M15", "side": side, "ticket": 100}


class QuoteAd:
    def __init__(self, bid, ask):
        self.bid, self.ask = bid, ask
        self.closed = []

    async def open_positions(self):
        return 0

    def tick(self, symbol):
        return {"bid": self.bid, "ask": self.ask}

    def close_position(self, ticket, symbol, side, volume, magic, deviation):
        self.closed.append((ticket, side, volume))
        return {"ticket": ticket}


def test_factory_passes_the_sell_side_into_the_group():
    g = make_group_factory({}, None, {})(_rec("SELL"))
    assert g.side == "SELL"


def test_factory_passes_the_buy_side_too():
    assert make_group_factory({}, None, {})(_rec("BUY", "g-buy")).side == "BUY"


@pytest.mark.parametrize("bad", [None, "", "sell", "LONG"])
def test_factory_refuses_a_missing_or_invalid_side(bad):
    rec = _rec("SELL")
    rec["side"] = bad
    with pytest.raises(ValueError, match="no valid side"):
        make_group_factory({}, None, {})(rec)


def test_factory_refuses_a_record_with_no_side_key():
    rec = _rec("SELL")
    del rec["side"]
    with pytest.raises(ValueError, match="no valid side"):
        make_group_factory({}, None, {})(rec)


def test_sell_group_from_factory_stops_out_when_the_htf_close_is_above_the_stop():
    g = make_group_factory({}, None, {})(_rec("SELL"))
    g.add_fill(100, 0.10, 1.1000, stop=1.1050)
    g.stop = 1.1050                                 # the short's stop, set explicitly (the HTF floor would derive another)
    # HTF close under the short's stop: no stop-out (a BUY rule would have fired here: close < stop).
    assert g.on_closed_bar(high=1.1001, close=1.0995, atr=None, stop_close=1.1000, stop_bar="b1", low=1.0990) is None
    assert g.closed is False
    # HTF close above the stop: stop-out, reason SL.
    assert g.on_closed_bar(high=1.1060, close=1.1060, atr=None, stop_close=1.1060, stop_bar="b2", low=1.1040) == "SL"
    assert g.closed is True


def test_sell_group_from_factory_closes_with_short_side_at_the_ask():
    g = make_group_factory({}, None, {})(_rec("SELL"))
    g.add_fill(100, 0.10, 1.1000, stop=1.1050)
    g.stop = 1.1050                                 # the short's stop, set explicitly (the HTF floor would derive another)
    ad = QuoteAd(bid=1.1058, ask=1.1060)
    bot = Bot(adapter=ad, dry_run=False, max_open=10, magic=7, group_factory=lambda rec: g)
    bot.groups["g-sell"] = g
    reason = asyncio.run(bot.manage_group("g-sell", high=1.1061, low=1.1040, close=1.1060, atr=None,
                                          stop_close=1.1060, stop_bar="b2"))
    assert reason == "SL"
    assert ad.closed == [(100, -1, 0.10)]          # position side -1: a short is closed by the adapter as a SELL side


def test_short_closed_at_the_ask_loses_when_price_rose():
    """The exit price a short pays is the ask (mid + half spread). Bug A closed it at the bid, which flattered it."""
    idx = pd.date_range("2025-09-24 06:00", periods=4, freq="5min")
    bars = pd.DataFrame({"open": [1.18020, 1.18020, 1.18020, 1.18020], "high": 1.1805, "low": 1.1795,
                         "close": 1.18020}, index=idx)
    sim = SimBroker({"EURUSD": {"M5": bars}}, idx, {"EURUSD": 0.00012}, 100000.0, ltf="M5", commission_per_lot=0.0)
    sim.set_index(0)
    t = sim.market_order("EURUSD", "SELL", 0.5, 1.1820, 0, 1, 20)["ticket"]     # fills at the bid 1.18014
    sim.set_index(1)
    fill = sim.close_position(t, "EURUSD", -1, 0.5, 1, 20)["fill_price"]
    assert fill == pytest.approx(1.18026)                                          # the ask at this bar
    assert sim.trades[-1]["pnl"] < 0                                               # short loses: ask > entry bid


def test_new_group_record_refuses_a_missing_side():
    from algolab.live.positions import new_group_record
    with pytest.raises(ValueError, match="no valid side"):
        new_group_record({"ticket": 1, "symbol": "EURUSD", "volume": 0.1, "group_id": "g"}, strategy="s")
