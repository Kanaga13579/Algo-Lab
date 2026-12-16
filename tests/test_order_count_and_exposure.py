"""Audit 2026-12-16: one broker read per run for the order count, and one pass for the exposure math.
The exposure tests compare the new code with the original two-pass logic, which is kept here as the reference."""
import asyncio
import importlib.util
import json
import math
from types import SimpleNamespace

import pytest

from algolab.framework import bot as bot_mod
from algolab.framework.bot import Bot
from algolab.live import framework_runner as fr
from algolab.profile import ROOT


# ---------- order-count check -------------------------------------------------------------------

class _Adapter:
    def __init__(self, open_count=0, fail_market=False):
        self.open_count = open_count
        self.open_calls = 0
        self.market_calls = 0
        self.fail_market = fail_market

    async def open_positions(self):
        self.open_calls += 1
        return self.open_count

    def market_order(self, symbol, side, lots, sl, tp, magic, deviation):
        self.market_calls += 1
        if self.fail_market:
            raise RuntimeError("no result from the broker")
        return {"ticket": 100 + self.market_calls, "fill_price": 1.1, "volume": lots}


def _rec(i=0):
    return {"strategy": "s", "symbol": "GBPUSD", "side": "BUY", "bar": f"b{i}", "lots": 0.1, "sl": 1.0, "tp": 1.2}


def _bot(adapter, max_open=2):
    return Bot(adapter=adapter, dry_run=False, max_open=max_open, magic=1, deviation=20)


def test_order_count_is_read_once_and_counted_up_by_fills():
    ad = _Adapter(open_count=0)
    bot = _bot(ad, max_open=2)

    async def run():
        results = [await bot._place(_rec(i)) for i in range(3)]
        return results

    res = asyncio.run(run())
    assert [r["executed"] for r in res] == [True, True, False]
    assert res[2]["why"] == "max open positions reached"
    assert ad.open_calls == 1                 # one broker read for three orders
    assert ad.market_calls == 2


def test_unknown_open_count_still_fails_closed():
    ad = _Adapter(open_count=None)
    bot = _bot(ad)
    res = asyncio.run(bot._place(_rec()))
    assert res["executed"] is False
    assert res["why"] == "open positions unknown - failing closed"
    assert ad.market_calls == 0


def test_error_on_an_order_forces_a_fresh_read():
    ad = _Adapter(open_count=0, fail_market=True)
    bot = _bot(ad)
    with pytest.raises(RuntimeError):
        asyncio.run(bot._place(_rec(0)))
    ad.fail_market = False
    asyncio.run(bot._place(_rec(1)))
    assert ad.open_calls == 2                 # the failed order may have gone through: the count was re-read


def test_refused_entry_from_the_executor_forces_a_fresh_read():
    ad = _Adapter(open_count=0)
    bot = _bot(ad)

    async def refuse(rec):
        return {"ok": False, "why": "peg refused"}

    bot.entry_executor = refuse
    res = asyncio.run(bot._place(_rec(0)))
    assert res["executed"] is False and res["why"] == "peg refused"
    bot.entry_executor = None
    asyncio.run(bot._place(_rec(1)))
    assert ad.open_calls == 2


# ---------- exposure: new single pass against the original two-pass logic -----------------------

def _old_open_exposure(ad, tracked, groups, account_ccy, symbol=None):
    """The original implementation, kept as the reference for the comparison."""
    risk = fr.open_planned_risk(ad, groups, account_ccy, symbol=symbol)
    recs = [r for r in tracked.values() if symbol is None or r.get("symbol") == symbol]
    if risk == float("inf"):
        return risk, 0.0, len(recs)
    lots = 0.0
    for rec in recs:
        lots += float(rec.get("volume") or 0.0)
        risk += fr._record_risk(ad, rec, account_ccy)
    return risk, lots, len(recs)


class _Ad:
    def symbol_info(self, sym):
        return {"contract_size": 100000.0}


def _same(a, b):
    for x, y in zip(a, b):
        if math.isinf(x) or math.isinf(y):
            assert x == y
        else:
            assert math.isclose(x, y, rel_tol=1e-12, abs_tol=1e-9), (a, b)


def _scenario(monkeypatch, *, unknown_rate=None, inf_group=False):
    monkeypatch.setattr(fr, "quote_to_account_rate",
                        lambda ad, sym, ccy: None if sym == unknown_rate else 1.0)
    tracked = {
        "1": {"symbol": "EURUSD", "volume": 0.10, "entry": 1.10, "sl": 1.09},
        "2": {"symbol": "GBPUSD", "volume": 0.20, "entry": 1.30, "sl": 1.29},
        "3": {"symbol": "EURUSD", "volume": 0.05, "entry": 1.10, "sl": 1.095},
        "4": {"symbol": "GBPUSD", "volume": 0.10, "group_id": "g1", "entry": 1.30, "sl": 1.29},
    }
    groups = {"g1": SimpleNamespace(group_id="g1", symbol="EURUSD", open_lots=0.3,
                                    planned_loss_distance=None if inf_group else 0.01),
              "g2": SimpleNamespace(group_id="g2", symbol="USDJPY", open_lots=0.0,
                                    planned_loss_distance=0.5)}
    return _Ad(), tracked, groups


@pytest.mark.parametrize("kwargs", [{}, {"inf_group": True}, {"unknown_rate": "GBPUSD"},
                                    {"unknown_rate": "EURUSD"}])
def test_new_exposure_matches_the_original(monkeypatch, kwargs):
    ad, tracked, groups = _scenario(monkeypatch, **kwargs)
    for symbol in (None, "EURUSD", "GBPUSD", "USDJPY", "XAUUSD"):
        _same(fr.open_exposure(ad, tracked, groups, "USD", symbol=symbol),
              _old_open_exposure(ad, tracked, groups, "USD", symbol=symbol))


def test_personal_entry_check_uses_one_pass(monkeypatch):
    ad, tracked, groups = _scenario(monkeypatch)
    calls = {"n": 0}
    real = fr.exposure_per_symbol

    def counting(*a, **k):
        calls["n"] += 1
        return real(*a, **k)

    monkeypatch.setattr(fr, "exposure_per_symbol", counting)
    personal = SimpleNamespace(portfolio_cap_pct=50.0, per_symbol_cap_pct=50.0, max_open_lots_per_instrument=None)
    ok, why = fr.personal_entry_check(ad, tracked, groups, "USD", 10000.0, personal, "EURUSD", 0.01, 5.0)
    assert calls["n"] == 1
    assert ok, why


# ---------- cycle timing reader ------------------------------------------------------------------

def _load_timing_script():
    spec = importlib.util.spec_from_file_location("cycle_timing", ROOT / "scripts" / "cycle_timing.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_cycle_timing_reader_summarises_the_report():
    mod = _load_timing_script()
    text = mod.summarise({"ts": "t", "dry_run": True, "may_trade": False, "blocked_by": "validation failed",
                          "timing_ms": {"framework_ms": 30.0, "account_ms": 10.0},
                          "mt5": {"calls": {"positions_get": 2, "copy_rates_from_pos": 3},
                                  "ms": {"positions_get": 4.0, "copy_rates_from_pos": 9.0}}})
    assert "entries blocked by: validation failed" in text
    assert "framework_ms" in text and "positions_get" in text and "all calls" in text
    assert "last cycle failed" in mod.summarise({"error": "boom", "ts": "t"})
