"""Audit 2026-12-12: dry-run speed. One terminal connection kept by the loop, symbols selected once per session,
the broker offset reused in a session, unchanged state files not rewritten, and per-call counts for the report."""
import asyncio
import sys
import types

import pytest

from algolab.live import adapter as A
from algolab.ops import state as st


class FakeMT5(types.ModuleType):
    def __init__(self):
        super().__init__("MetaTrader5")
        self.calls = {}
        self.TIMEFRAME_M1 = 1

    def _c(self, name):
        self.calls[name] = self.calls.get(name, 0) + 1

    def initialize(self, **kw):
        self._c("initialize"); return True

    def shutdown(self):
        self._c("shutdown")

    def last_error(self):
        return (0, "")

    def terminal_info(self):
        self._c("terminal_info")
        return types.SimpleNamespace(connected=True)

    def symbol_select(self, symbol, enable):
        self._c("symbol_select")
        self.selected = getattr(self, "selected", []) + [symbol]
        return True

    def symbol_info_tick(self, symbol):
        self._c("symbol_info_tick")
        import time as _t
        return types.SimpleNamespace(time=_t.time() + 7200.0)     # server clock = UTC + 2 h (the configured offset)

    def copy_rates_from_pos(self, symbol, tf, start, count):
        self._c("copy_rates_from_pos")
        import time as _t
        t = int(_t.time() + 7200) - 60 * count
        return [{"time": t + 60 * i, "open": 1.1, "high": 1.1, "low": 1.1, "close": 1.1} for i in range(count)]


@pytest.fixture
def fake_mt5(monkeypatch):
    mod = FakeMT5()
    monkeypatch.setitem(sys.modules, "MetaTrader5", mod)
    monkeypatch.setattr(A, "_SESSION", {"open": False, "mt5": None})
    monkeypatch.setattr(A, "_SELECTED", set())
    monkeypatch.setattr(A, "_OFFSET_MEMO", {"value": None, "source": "", "at": 0.0})
    monkeypatch.setattr(A, "KEEP_SESSION", False)
    yield mod
    monkeypatch.setattr(A, "KEEP_SESSION", False)


async def _cycle(candles_for=("EURUSD",)):
    async with A.Mt5Adapter() as ad:
        for sym in candles_for:
            await ad.candles(sym, "M1", 5)


def test_by_default_every_cycle_connects_and_disconnects(fake_mt5):
    asyncio.run(_cycle()); asyncio.run(_cycle())
    assert fake_mt5.calls["initialize"] == 2 and fake_mt5.calls["shutdown"] == 2


def test_with_the_loop_session_one_connection_serves_many_cycles(fake_mt5, monkeypatch):
    monkeypatch.setattr(A, "KEEP_SESSION", True)
    for _ in range(4):
        asyncio.run(_cycle())
    assert fake_mt5.calls["initialize"] == 1
    assert fake_mt5.calls.get("shutdown", 0) == 0
    A.close_session()
    assert fake_mt5.calls["shutdown"] == 1


def test_a_failed_cycle_drops_the_session_so_the_next_one_reconnects(fake_mt5, monkeypatch):
    monkeypatch.setattr(A, "KEEP_SESSION", True)
    async def bad():
        async with A.Mt5Adapter():
            raise A.AdapterError("broker says no")
    with pytest.raises(A.AdapterError):
        asyncio.run(bad())
    assert fake_mt5.calls["shutdown"] == 1 and not A._SESSION["open"]
    asyncio.run(_cycle())
    assert fake_mt5.calls["initialize"] == 2


def test_symbol_select_and_broker_offset_are_reused_within_a_session(fake_mt5, monkeypatch):
    monkeypatch.setattr(A, "KEEP_SESSION", True)
    asyncio.run(_cycle(("EURUSD", "EURUSD")))
    asyncio.run(_cycle(("EURUSD",)))
    assert fake_mt5.selected.count("EURUSD") == 1             # EURUSD selected once per session, not per candles() call
    assert fake_mt5.calls["terminal_info"] == 1               # the offset was measured once, not every cycle
    A.close_session()


def test_call_stats_count_each_broker_call(fake_mt5):
    A.reset_call_stats()
    asyncio.run(_cycle())
    stats = A.call_stats()
    assert stats["calls"]["copy_rates_from_pos"] == 1
    assert stats["calls"]["symbol_info_tick"] >= 1
    assert all(ms >= 0 for ms in stats["ms"].values())
