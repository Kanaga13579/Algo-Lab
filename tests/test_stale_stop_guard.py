"""Fail-closed stop guard (owner, 2026-12-18): a BUY stop at or above the entry, or a SELL stop at or below it, is
refused before the broker or the replay adapter sees the order."""
import asyncio

import pytest

from algolab.framework.bot import Bot
from algolab.framework.order_guard import stale_stop


@pytest.mark.parametrize("side,entry,stop,expected", [
    ("BUY", 1.2500, 1.2465, False),     # valid: stop below entry
    ("BUY", 1.2500, 1.2500, True),      # stop equal to entry is refused
    ("BUY", 1.2500, 1.2505, True),      # stop above entry is refused (the stale case)
    ("SELL", 1.2500, 1.2535, False),    # valid: stop above entry
    ("SELL", 1.2500, 1.2500, True),
    ("SELL", 1.2500, 1.2465, True),     # stop below entry is refused for a SELL
    ("BUY", float("nan"), 1.2465, True),
    ("BUY", 1.2500, None, True),
    ("HOLD", 1.2500, 1.2465, True),     # unknown side
])
def test_stale_stop_rule(side, entry, stop, expected):
    assert stale_stop(side, entry, stop) is expected


class _Adapter:
    def __init__(self, ask=1.2510, bid=1.2508):
        self._q = {"ask": ask, "bid": bid}
        self.orders = 0

    def tick(self, symbol):
        return dict(self._q)

    async def open_positions(self):
        return 0

    def market_order(self, *a, **k):
        self.orders += 1
        return {"ticket": 1, "fill_price": self._q["ask"], "volume": a[2]}


def _rec(sl, entry=1.2500, side="BUY"):
    return {"symbol": "GBPUSD", "side": side, "lots": 0.01, "sl": sl, "tp": 0.0, "entry": entry,
            "strategy": "s", "bar": "b1"}


def _place(adapter, rec):
    bot = Bot(adapter=adapter, dry_run=False, max_open=5, magic=1, deviation=20)
    return asyncio.run(bot._place(rec))


def test_stop_above_the_entry_is_refused_before_the_broker():
    ad = _Adapter()
    out = _place(ad, _rec(sl=1.2505, entry=1.2500))
    assert out["executed"] is False and "stale stop" in out["why"]
    assert ad.orders == 0


def test_stop_below_entry_but_above_the_quote_is_refused_before_the_broker():
    # The key entry 1.2520 is fine and the stop 1.2515 is below it, but the ask is 1.2510: the stop is already
    # above the price the order would fill at.
    ad = _Adapter(ask=1.2510)
    out = _place(ad, _rec(sl=1.2515, entry=1.2520))
    assert out["executed"] is False and "vs the quote" in out["why"]
    assert ad.orders == 0


def test_a_valid_stop_is_still_sent():
    ad = _Adapter(ask=1.2510)
    out = _place(ad, _rec(sl=1.2465, entry=1.2500))
    assert out["executed"] is True
    assert ad.orders == 1


# ---- Step 3 (approved two-case rule): the quote that CLOSES the position decides whether a stop is on the right side ----

from algolab.framework import order_guard as G  # noqa: E402


@pytest.mark.parametrize("side,stop,bid,ask,crossed", [
    ("BUY", 1.2465, 1.2508, 1.2510, False),   # BUY closes at the bid: stop below the bid is fine
    ("BUY", 1.2509, 1.2508, 1.2510, True),    # stop between bid and ask: crossed for a BUY
    ("BUY", 1.2508, 1.2508, 1.2510, True),    # stop equal to the bid is refused
    ("SELL", 1.2535, 1.2508, 1.2510, False),  # SELL closes at the ask: stop above the ask is fine
    ("SELL", 1.2509, 1.2508, 1.2510, True),   # stop between bid and ask: crossed for a SELL
    ("SELL", 1.2510, 1.2508, 1.2510, True),   # stop equal to the ask is refused
    ("BUY", float("nan"), 1.2508, 1.2510, True),
    ("BUY", 1.2465, None, 1.2510, True),
    ("SELL", 1.2535, 1.2512, 1.2510, True),   # ask below bid: bad quote
    ("HOLD", 1.2465, 1.2508, 1.2510, True),
])
def test_crossed_market_uses_the_quote_that_closes_the_position(side, stop, bid, ask, crossed):
    assert G.crossed_market(side, stop, bid, ask) is crossed


def test_moved_stop_action_is_sl_only_when_crossed():
    assert G.moved_stop_action("SELL", 1.2535, 1.2508, 1.2510) is None
    assert G.moved_stop_action("SELL", 1.2509, 1.2508, 1.2510) == "SL"
    assert G.moved_stop_action("BUY", 1.2465, 1.2508, 1.2510) is None
    assert G.moved_stop_action("BUY", 1.2509, 1.2508, 1.2510) == "SL"


def test_a_sell_is_refused_before_the_broker_when_its_stop_is_under_the_ask():
    ad = _Adapter(ask=1.2510, bid=1.2508)
    out = _place(ad, _rec(sl=1.2509, entry=1.2500, side="SELL"))
    assert out["executed"] is False and "vs the quote" in out["why"]
    assert ad.orders == 0


def test_a_sell_with_a_valid_stop_above_the_ask_is_sent():
    ad = _Adapter(ask=1.2510, bid=1.2508)
    out = _place(ad, _rec(sl=1.2535, entry=1.2500, side="SELL"))
    assert out["executed"] is True and ad.orders == 1
