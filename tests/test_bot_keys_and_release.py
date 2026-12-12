"""Audit 2026-12-12: ladder orders keep one identity across cycles; transient refusals release the setup."""
import asyncio
from types import SimpleNamespace

import pandas as pd

from algolab.framework.bot import Bot, is_transient
from algolab.framework.symbol import CandleCache


def _df(n):
    idx = pd.date_range("2026-01-07 10:00", periods=n, freq="min")
    return pd.DataFrame({"open": 1.1, "high": 1.1, "low": 1.1, "close": 1.1}, index=idx)


class FakeStrategy:
    name = "fake"
    entry_index = None
    timeframe = "M1"
    count = 5

    def __init__(self, sig):
        self.sig = sig
        self.symbol = SimpleNamespace(name="EURUSD")

    def signal(self, df):
        return self.sig


def _cache(n):
    c = CandleCache()
    c._frames[("EURUSD", "M1")] = _df(n)
    return c


SIG = {"side": "BUY", "order_key": "ocl1|1.100000", "lots": 0.1, "sl": 1.0, "tp": 0.0}


def _run(bot, n):
    return asyncio.run(bot.run_once(_cache(n)))


def test_same_ladder_order_on_a_later_bar_is_not_traded_twice():
    bot = Bot(adapter=None, strategies=[FakeStrategy(SIG)], dry_run=True)
    first = _run(bot, 6)
    later = _run(bot, 7)                       # same order, one bar later (catch-up)
    assert len(first) == 1 and first[0]["why"] == "dry run"
    assert later == []                         # already seen: no second offer


def test_transient_refusal_releases_the_setup_for_a_later_cycle():
    released = []

    async def on_unseen(key):
        released.append(key)

    bot = Bot(adapter=None, strategies=[FakeStrategy(SIG)], dry_run=False,
              gate=lambda rec: (False, "spread too wide for ATR"), on_unseen=on_unseen)
    first = _run(bot, 6)
    again = _run(bot, 7)
    assert first[0]["why"] == "spread too wide for ATR"
    assert len(again) == 1                     # offered again
    assert len(released) == 4                  # two refusals, each releasing the order key and the setup key


def test_final_refusal_keeps_the_setup_marked():
    bot = Bot(adapter=None, strategies=[FakeStrategy(SIG)], dry_run=False,
              gate=lambda rec: (False, "size below broker minimum or invalid stop"))
    _run(bot, 6)
    assert _run(bot, 7) == []                  # not offered again


def test_transient_classifier():
    assert is_transient("spread too wide for ATR")
    assert is_transient("entry gate: 3 closed trades with R, need 30 before more entries")
    assert is_transient("prop: order would breach the drawdown floor")
    assert is_transient("buffer room used: open risk 1.00 + this order 2.00 exceeds the portfolio cap")
    assert not is_transient("dry run")
    assert not is_transient("order skipped, missing ['lots']")
    assert not is_transient("size below broker minimum or invalid stop")
