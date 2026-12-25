"""An untracked filled position (its group could not be built or joined) halts new entries in-process and fires the
on_halt hook (live: engages the KILL switch). Bug A's invalid side is the first case that reaches this path."""
import asyncio

import pytest

from algolab.framework.bot import Bot


class NoAd:
    async def open_positions(self):
        return 0


def _bot(on_halt=None, factory=None):
    return Bot(adapter=NoAd(), dry_run=False, max_open=10, magic=7, group_factory=factory, on_halt=on_halt)


def _bad_factory(rec):
    raise ValueError("ladder fill 101 has no valid side None: refusing to build its group")


def test_group_failure_after_a_fill_halts_entries_and_calls_the_hook():
    reasons = []
    bot = _bot(on_halt=reasons.append, factory=_bad_factory)
    rec = {"lots": 0.1, "sl": 1.1050, "tp": 0, "symbol": "EURUSD", "side": "SELL", "ladder": True}
    filled = asyncio.run(bot._after_fill(rec, {"ticket": 101, "fill_price": 1.1000, "volume": 0.1}))
    assert "group_error" in filled
    assert bot.halted and "101" in bot.halted
    assert len(reasons) == 1 and reasons[0] == bot.halted


def test_halted_bot_refuses_new_entries_in_place_and_run_once():
    bot = _bot(factory=_bad_factory)
    asyncio.run(bot.halt("test: untracked fill"))
    out = asyncio.run(bot._place({"symbol": "EURUSD", "side": "BUY", "lots": 0.1, "sl": 1.0, "tp": 0}))
    assert out["executed"] is False and "halted" in out["why"]
    assert asyncio.run(bot.run_once()) == [{"halted": "test: untracked fill"}]


def test_first_halt_reason_is_kept_and_a_failing_hook_does_not_clear_the_halt():
    def boom(reason):
        raise OSError("disk full")
    bot = _bot(on_halt=boom)
    asyncio.run(bot.halt("first"))
    asyncio.run(bot.halt("second"))
    assert bot.halted == "first"                      # the in-process halt holds even though the hook failed


def test_no_hook_still_halts_in_process():
    bot = _bot()
    asyncio.run(bot.halt("no hook configured"))
    assert bot.halted == "no hook configured"
