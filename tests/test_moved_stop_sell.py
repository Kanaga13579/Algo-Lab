"""Step 3: a moved (breakeven or trailed) stop that has crossed the market closes the position at market, reason SL,
for both sides. The effective stop is min(stop, trail) for a SELL and max(stop, trail) for a BUY (manage_group)."""
import asyncio

from algolab.framework.bot import Bot
from algolab.framework.protect import Protection
from algolab.framework.strategies.ladder.group import PositionGroup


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


def _sell_group_with_child(stop, trail):
    g = PositionGroup(group_id="cycle-1", symbol="EURUSD", htf_low=1.2000, protection=Protection(atr_trail_enabled=True),
                      target_rr=None, pip=0.0001, side="SELL")
    g.add_fill(100, 0.10, 1.1000, stop=1.1050)
    g.be_armed = True
    g.stop = stop
    g.trail = trail
    return g


def _run_manage(ad, g, close=1.0995):
    bot = Bot(adapter=ad, dry_run=False, max_open=10, magic=7, group_factory=lambda rec: g)
    bot.groups["cycle-1"] = g
    return asyncio.run(bot.manage_group("cycle-1", high=max(close, 1.1001), low=1.0990, close=close, atr=None))


def test_sell_trail_above_the_ask_is_not_a_moved_stop_close():
    ad = QuoteAd(bid=1.0998, ask=1.1000)
    g = _sell_group_with_child(stop=1.1050, trail=1.1020)        # effective stop 1.1020 is above the ask
    assert _run_manage(ad, g) is None
    assert ad.closed == [] and g.closed is False


def test_sell_trail_crossed_under_the_ask_closes_at_market_with_reason_sl():
    ad = QuoteAd(bid=1.0998, ask=1.1000)
    g = _sell_group_with_child(stop=1.1050, trail=1.0995)        # effective stop 1.0995 is under the ask: crossed
    assert _run_manage(ad, g) == "SL"
    assert ad.closed == [(100, -1, 0.10)] and g.closed is True   # a SELL group closes with position side -1


def _buy_group_with_child(stop, trail):
    g = PositionGroup(group_id="cycle-1", symbol="EURUSD", htf_low=1.0950, protection=Protection(atr_trail_enabled=True),
                      target_rr=None, pip=0.0001, side="BUY")
    g.add_fill(100, 0.10, 1.1000, stop=1.0950)
    g.be_armed = True
    g.stop = stop
    g.trail = trail
    return g


def test_buy_trail_under_the_bid_is_not_a_moved_stop_close():
    ad = QuoteAd(bid=1.1000, ask=1.1002)
    g = _buy_group_with_child(stop=1.0990, trail=1.0995)         # effective stop 1.0995 is under the bid
    assert _run_manage(ad, g) is None and g.closed is False


def test_buy_trail_crossed_over_the_bid_closes_at_market_with_reason_sl():
    ad = QuoteAd(bid=1.1000, ask=1.1002)
    g = _buy_group_with_child(stop=1.0990, trail=1.1005)         # effective stop 1.1005 is over the bid: crossed
    assert _run_manage(ad, g, close=1.1010) == "SL"               # close above the trail, so only the moved-stop rule fires
    assert ad.closed == [(100, 1, 0.10)] and g.closed is True    # a BUY group closes with position side +1
