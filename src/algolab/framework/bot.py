"""Bot: runs a list of strategies, dedupes signals, and places orders only when allowed.

Safety defaults (same as the live pipeline):
  - dry_run=True: signals are reported, nothing is sent to the broker.
  - An error in one strategy or one order is recorded and the others still run.
  - If the open-position count is unknown, no order is placed (fail closed).
  - Each (strategy, symbol, side, bar time) is acted on once. The key is handed to on_seen BEFORE the order,
    so a store that persists it (the live cycle does) also prevents a repeat after a restart. If the key
    cannot be stored, the signal is not traded.
  - on_fill runs immediately after a real fill, before anything else, so the position is recorded the moment it
    exists. If recording fails the fill is still reported (record_error) and the next reconciliation catches it.
  - gate(rec) runs before sizing (e.g. prop-firm rules). A False result skips the signal with a reason.
  - sizer(rec) may return {"skip": reason} to skip with a specific reason, or None for a generic skip.
"""
from __future__ import annotations

import asyncio
import inspect
import logging
from dataclasses import dataclass, field
from typing import Any, Callable

from algolab.framework.strategies import MultiTimeframeStrategy, Strategy
from algolab.framework.strategies.ladder.group import PositionGroup
from algolab.framework.order_guard import crossed_market, stale_stop, moved_stop_action
from algolab.framework.symbol import CandleCache
from algolab.framework.strategies.seq import funnel as F   # gate scopes per strategy (plan rev 2, Phase 5)
import re as _re

log = logging.getLogger("algolab.bot")
REQUIRED_ORDER_KEYS = ("lots", "sl", "tp")
# Refusals that can clear on a later cycle (spread, slots, margin, prop and session gates, the entry gate, an
# unmanaged position). A setup refused for one of these is released, so a later cycle may offer it again while
# it is still in the catch-up window (audit 2026-12-12). Any other refusal, every error and every dry run is final.
TRANSIENT_REFUSALS = (
    "spread too wide", "max open positions", "open positions unknown", "margin ", "entry gate", "warm-up",
    "prop", "session", "outside the session", "buffer room", "per-symbol risk cap", "max_open_lots",
    "open risk", "order risk", "order has no lots", "unmanaged", "daily loss",
)


def is_transient(why: str) -> bool:
    return any(str(why).startswith(p) for p in TRANSIENT_REFUSALS)


async def _maybe_await(value):
    return await value if inspect.isawaitable(value) else value


def _reason_key(why) -> str:
    """A refusal reason with its numbers replaced by #, so "margin 12.3 exceeds ..." and "margin 15 exceeds ..." count
    as one reason (plan rev 2, Phase 5). Long reasons are cut to 80 characters."""
    text = str(why or "unknown")
    return _re.sub(r"[-+]?\d[\d.,]*", "#", text)[:80]


def _count(counts: dict, s, entry_index, symbol: str, event: str, n: int = 1) -> None:
    """Adds n to one event counter of one (strategy, entry index, symbol). Plain dicts, so the result is JSON-ready."""
    key = f"{s}|{entry_index}|{symbol}"
    row = counts.setdefault(key, {})
    row[event] = row.get(event, 0) + n



@dataclass
class Bot:
    adapter: Any                                    # Mt5Adapter, or any object with the same methods
    strategies: list[Strategy] = field(default_factory=list)
    dry_run: bool = True
    max_open: int = 3
    magic: int = 0
    deviation: int = 20
    on_signal: Callable[[dict], Any] | None = None  # optional hook (alerts, logging); may be async
    sizer: Callable[[dict], Any] | None = None      # signal -> {"lots", "sl", "tp"} | {"skip": why} | None
    gate: Callable[[dict], tuple[bool, str]] | None = None
    on_fill: Callable[[dict], Any] | None = None    # called right after a real fill; may be async
    entry_executor: Callable[[dict], Any] | None = None   # plan 6.10: places the entry (peg); None = market
    on_seen: Callable[[str], Any] | None = None     # persists a signal key before its order; may be async
    on_unseen: Callable[[str], Any] | None = None   # removes a key again after a transient refusal; may be async
    seen: set = field(default_factory=set, repr=False)
    # Event counts per "strategy|entry_index|symbol" (plan rev 2, Phase 4). Counting only: no decision reads it.
    event_counts: dict = field(default_factory=dict, repr=False)
    group_factory: Callable[[dict], PositionGroup | None] | None = None   # rec -> the MTF cycle's group, or None
    groups: dict = field(default_factory=dict, repr=False)               # group_id -> PositionGroup
    # Set when a filled position may be untracked (its group could not be built or joined). No new entries while set.
    halted: str | None = field(default=None, repr=False)
    on_halt: Callable[[str], Any] | None = None     # persists the halt (live: the KILL switch); may be async
    fills: dict = field(default_factory=dict, repr=False)                # ticket -> broker fill of a group close (A10)
    # Open-position count for the order-count check (audit 2026-12-16). Read from the broker once per run, then counted
    # up by each fill booked in this run. Any doubt clears it, so the next check reads the broker again.
    _open_count: int | None = field(default=None, repr=False)
    _open_known: bool = field(default=False, repr=False)

    def add(self, strategy: Strategy) -> "Bot":
        self.strategies.append(strategy)
        return self

    async def _open_now(self) -> int | None:
        """Open positions for the order-count check: one broker read per run, then counted up by each booked fill.
        None (unknown) makes the caller refuse, as before (fail closed)."""
        if not self._open_known:
            self._open_count = await self.adapter.open_positions()
            self._open_known = self._open_count is not None
        return self._open_count

    def _forget_open_count(self) -> None:
        """Called whenever an entry may have reached the broker without a clean booked fill (an error, a refusal
        from the entry executor). The next order-count check then reads the broker again."""
        self._open_known = False
        self._open_count = None

    async def halt(self, reason: str) -> None:
        """Stop new entries until the process is restarted and the halt is cleared. The first reason is kept."""
        if self.halted is None:
            self.halted = reason
        log.critical("entries halted: %s", reason)
        if self.on_halt:
            try:
                await _maybe_await(self.on_halt(reason))
            except Exception as e:              # the in-process halt above still holds
                log.critical("halt could not be persisted: %s", e)

    async def _place(self, rec: dict) -> dict:
        if self.halted:
            return {**rec, "executed": False, "why": f"entries halted: {self.halted}"}
        if self.gate:
            ok, why = self.gate(rec)
            if not ok:
                return {**rec, "executed": False, "why": why}
        if self.sizer and (rec.get("ladder") or any(k not in rec for k in REQUIRED_ORDER_KEYS)):
            plan = await _maybe_await(self.sizer(rec))
            if isinstance(plan, dict) and "skip" in plan:
                return {**rec, "executed": False, "why": plan["skip"]}
            if not plan:
                return {**rec, "executed": False, "why": "size below broker minimum or invalid stop"}
            rec = {**rec, **plan}
        missing = [k for k in REQUIRED_ORDER_KEYS if k not in rec]
        if missing:
            return {**rec, "executed": False, "why": f"order skipped, missing {missing}"}
        # Fail closed (2026-12-18): a stop on the wrong side of the entry, or of the quote the order fills at, is refused
        # before the broker or the replay adapter sees it.
        side = rec.get("side")
        if "entry" in rec and stale_stop(side, rec["entry"], rec["sl"]):
            return {**rec, "executed": False, "why": "stale stop: refused before the broker"}
        # The stop must be on the wrong side of the quote that CLOSES the position: a BUY is closed at the bid, a SELL at
        # the ask (order_guard.crossed_market, approved two-case rule).
        tick_fn = getattr(self.adapter, "tick", None)
        if callable(tick_fn) and rec.get("symbol") is not None:
            q = await _maybe_await(tick_fn(rec["symbol"]))
            qd = q if isinstance(q, dict) else {}
            if crossed_market(side, rec["sl"], qd.get("bid"), qd.get("ask")):
                return {**rec, "executed": False, "why": "stale stop vs the quote: refused before the broker"}
        if self.dry_run:
            return {**rec, "executed": False, "why": "dry run"}
        open_now = await self._open_now()
        if open_now is None:
            return {**rec, "executed": False, "why": "open positions unknown - failing closed"}
        if open_now >= self.max_open:
            return {**rec, "executed": False, "why": "max open positions reached"}
        if self.entry_executor is not None:
            try:
                out = await _maybe_await(self.entry_executor(rec))
            except Exception:
                self._forget_open_count()
                raise
            if not out.get("ok"):
                self._forget_open_count()           # a peg may have left a partial fill: re-read next time
                return {**rec, "executed": False, "why": out["why"]}
            res = {k: v for k, v in out.items() if k != "ok"}
        else:
            try:
                res = await asyncio.to_thread(self.adapter.market_order, rec["symbol"], rec["side"],
                                              rec["lots"], rec["sl"], rec["tp"],
                                              self.magic, self.deviation)
            except Exception:
                self._forget_open_count()           # the order may have gone through: re-read next time
                raise
        return await self._after_fill(rec, res)

    async def _after_fill(self, rec: dict, res: dict) -> dict:
        """Books a real fill: the record, the group. Shared by new entries and top-ups (plan 6.10)."""
        filled = {**rec, "executed": True, **res}
        filled["lots"] = float(res.get("volume") or rec["lots"])     # the volume that actually filled
        if self._open_known and self._open_count is not None:
            self._open_count += 1                                     # the position exists now (counted before on_fill)
        if self.on_fill:
            try:
                await _maybe_await(self.on_fill(filled))
            except Exception as e:                  # the fill is real: report it, do not hide it
                log.critical("fill %s recorded with error: %s (reconciliation will check it)",
                             res.get("ticket"), e)
                filled["record_error"] = f"{type(e).__name__}: {e}"
        try:
            group = self.group_factory(rec) if self.group_factory else None
            if group is None and rec.get("group_id") in self.groups:        # a top-up joins its open group
                group = self.groups[rec["group_id"]]
            if group is not None:
                group = self.groups.setdefault(group.group_id, group)
                price = res.get("fill_price", res.get("price"))       # market orders: fill_price; peg: price
                if price is None:
                    raise KeyError("fill price missing from the broker result")
                group.add_fill(ticket=int(res["ticket"]), lots=filled["lots"], price=float(price),
                               stop=rec.get("sl"))                                  # audit A6: the broker stop
                filled["group_id"] = group.group_id
        except Exception as e:                  # the position exists but is untracked: report and halt entries
            log.critical("fill %s not added to its group: %s", res.get("ticket"), e)
            filled["group_error"] = f"{type(e).__name__}: {e}"
            await self.halt(f"fill {res.get('ticket')} not in a group: {type(e).__name__}: {e}")
        return filled

    async def _release(self, keys: list[str]) -> None:
        """Forget keys after a transient refusal. A key that cannot be removed from the store stays marked (fail closed)."""
        self.seen.difference_update(keys)
        if self.on_unseen:
            for k in keys:
                try:
                    await _maybe_await(self.on_unseen(k))
                except Exception as e:
                    log.error("could not release signal key %s: %s (kept marked)", k, e)
                    self.seen.update(keys)
                    return

    async def place_remainder(self, rec: dict) -> dict:
        """Plan 6.10 top-up: the unplaced rest of an entry from an earlier cycle. The same gates and entry
        executor as a new entry, but no sizing: the lots are fixed by the original plan. A ladder remainder
        is added only to its own group, which must still be open (fail closed)."""
        if self.gate:
            ok, why = self.gate(rec)
            if not ok:
                return {**rec, "executed": False, "why": why}
        if self.dry_run:
            return {**rec, "executed": False, "why": "dry run"}
        gid = rec.get("group_id")
        if gid is not None:
            g = self.groups.get(gid)
            # A group that exists must be open. A group that is missing is refused only when a child already
            # filled (it closed). An entry that never filled has no group yet: its first fill creates it, from
            # the context the remainder carries (fail closed when that context is missing).
            if (g is not None and g.closed) or (g is None and rec.get("started")):
                return {**rec, "executed": False, "why": f"top-up refused: group {gid} is not open"}
            if g is None and not (rec.get("ladder") and rec.get("htf_low") is not None and rec.get("ltf")):
                return {**rec, "executed": False, "why": f"top-up refused: group {gid} context missing (fail closed)"}
        open_now = await self._open_now()
        if open_now is None:
            return {**rec, "executed": False, "why": "open positions unknown - failing closed"}
        if open_now >= self.max_open:
            return {**rec, "executed": False, "why": "max open positions reached"}
        if self.entry_executor is None:
            return {**rec, "executed": False, "why": "top-up refused: no entry executor (fail closed)"}
        try:
            out = await _maybe_await(self.entry_executor(rec))
        except Exception:
            self._forget_open_count()
            raise
        if not out.get("ok"):
            self._forget_open_count()
            return {**rec, "executed": False, "why": out["why"]}
        res = {k: v for k, v in out.items() if k != "ok"}
        return await self._after_fill(rec, res)

    async def manage_group(self, group_id: str, *, high: float, low: float, close: float,
                           atr: float | None, stop_close: float | None = None,
                           stop_bar: str | None = None) -> str | None:
        """Exit check for one group on the latest bar. Closes every child at the broker when the group
        decides to exit. If a broker close fails, the group is reopened: the children are still live, so the
        group stays open and is checked again next time (fail closed). Returns the exit reason or None."""
        g = self.groups.get(group_id)
        if g is None or g.closed or g.open_lots <= 0:
            return None
        reason = g.intrabar_exit(high=high, low=low) or g.on_closed_bar(
            high=high, close=close, atr=atr, stop_close=stop_close, stop_bar=stop_bar, low=low)
        if reason is None and (g.be_armed or g.trail is not None):
            # Approved (Step 3): a moved stop that has already crossed the market closes the position at market, reason SL.
            # The effective stop is the tighter of the stop and the trail: max for a BUY, min for a SELL.
            tick_fn = getattr(self.adapter, "tick", None)
            if callable(tick_fn):
                q = await _maybe_await(tick_fn(g.symbol))
                qd = q if isinstance(q, dict) else {}
                if g.trail is None:
                    eff = g.stop
                elif g.side == "SELL":
                    eff = min(g.stop, g.trail)
                else:
                    eff = max(g.stop, g.trail)
                if moved_stop_action(g.side, eff, qd.get("bid"), qd.get("ask")) == "SL":
                    reason = g._close_all("SL")       # same bookkeeping as the group's own exits (reopened on a failed close)
        if reason is None:
            return None
        side = -1 if g.side == "SELL" else 1      # the POSITION side the adapter closes: 1 = BUY, -1 = SELL
        failed = []
        for child in list(g.children):
            try:
                res = await asyncio.to_thread(self.adapter.close_position, child.ticket, g.symbol, side,
                                              child.lots, self.magic, self.deviation)
                if isinstance(res, dict) and res.get("fill_price") is not None:
                    self.fills[child.ticket] = float(res["fill_price"])     # the real exit, not the bar close
                g.children = [c for c in g.children if c.ticket != child.ticket]   # closed: no longer open
            except Exception as e:
                failed.append(child.ticket)
                log.critical("group %s close failed for ticket %s: %s", group_id, child.ticket, e)
        if failed:
            g.reopen()
            return None
        return reason

    async def run_once(self, candle_cache: CandleCache | None = None) -> list[dict]:
        """candle_cache: the cycle's shared fetches (see CandleCache). None = a cache for this call only."""
        results: list[dict] = []
        if self.halted:                          # an untracked position exists: no entries this run
            return [{"halted": self.halted}]
        cache = CandleCache() if candle_cache is None else candle_cache
        for s in self.strategies:
            skey = f"{s.name}|{getattr(s, 'entry_index', None)}|{s.symbol.name}"
            try:
                with F.scope(skey):
                    if isinstance(s, MultiTimeframeStrategy) or getattr(s, "uses_frames", False):
                        if getattr(s, "needs_frames", True) is False:      # plan rev 3: no bars fetched, no order possible
                            frames, df = {}, None
                        else:
                            frames = {tf: await cache.get(self.adapter, s.symbol, tf, s.count)
                                      for tf in s.timeframes}
                            df = frames[s.timeframes[-1]]   # bar identity comes from the lower timeframe
                        sig = s.signal_frames(frames)
                    else:
                        df = await cache.get(self.adapter, s.symbol, s.timeframe, s.count)
                        sig = s.signal(df)
            except Exception as e:                      # one broken strategy must not stop the rest
                log.error("strategy %s failed: %s", s.name, e)
                results.append({"strategy": s.name, "error": f"{type(e).__name__}: {e}"})
                _count(self.event_counts, s.name, getattr(s, "entry_index", None), s.symbol.name, "strategy_error")
                continue
            _count(self.event_counts, s.name, getattr(s, "entry_index", None), s.symbol.name, "bars_evaluated")
            sigs = sig if isinstance(sig, list) else [sig]
            for one in sigs:
                if not one:
                    continue
                _count(self.event_counts, s.name, getattr(s, "entry_index", None), s.symbol.name, "signals")
                bar = str(df.index[-2]) if len(df) >= 2 else str(df.index[-1])
                if one.get("order_key"):
                    # Audit 2026-12-12: a ladder order's identity is its own key (its OCL and price), not the bar it was
                    # seen on. The same order offered again on a later cycle (catch-up) is then not traded twice.
                    key = f"{s.name}|{s.symbol.name}|{one['side']}|{one['order_key']}"
                else:
                    key = f"{s.name}|{s.symbol.name}|{one['side']}|{bar}"
                # One setup, one order: two strategies on the same symbol, side and bar (and, for a ladder child,
                # the same order_key) are the same trade. Found by the e2e replay: seq_ocl_sell_fail_top and
                # _bottom both fired. Distinct ladder children of one strategy have distinct order_keys.
                setup = (f"setup|{s.symbol.name}|{one['side']}|{one['order_key']}" if one.get("order_key")
                         else f"setup|{s.symbol.name}|{one['side']}|{bar}")
                if key in self.seen or (setup and setup in self.seen):
                    _count(self.event_counts, s.name, getattr(s, "entry_index", None), s.symbol.name, "duplicate")
                if key in self.seen:
                    continue
                if setup and setup in self.seen:
                    log.warning("signal %s skipped: the same setup was already acted on (%s)", key, setup)
                    continue
                keys = [key] + ([setup] if setup else [])
                self.seen.update(keys)                  # marked before acting: no duplicate orders on retry
                try:
                    if self.on_seen:
                        for k in keys:
                            await _maybe_await(self.on_seen(k))
                except Exception as e:
                    log.critical("signal %s not traded: could not persist its key (%s)", key, e)
                    self.seen.difference_update(keys)
                    results.append({"strategy": s.name, "symbol": s.symbol.name, "executed": False,
                                    "error": f"key not persisted: {type(e).__name__}: {e}"})
                    continue

                entry_index = getattr(s, "entry_index", None)   # which framework.json entry (two may share a name)
                rec = {"strategy": s.name, "symbol": s.symbol.name, "bar": bar, "entry_index": entry_index, **one}
                try:
                    rec = await self._place(rec)
                    if (rec.get("executed") is False and "error" not in rec
                            and is_transient(rec.get("why", ""))):
                        await self._release(keys)       # may clear later: the setup can be offered again
                except Exception as e:                  # an order error must not stop the other signals
                    log.error("order for %s failed: %s", key, e)
                    rec = {"strategy": s.name, "symbol": s.symbol.name, "bar": bar, "entry_index": entry_index, **one,
                           "executed": False, "error": f"{type(e).__name__}: {e}"}
                ei = getattr(s, "entry_index", None)
                if rec.get("executed") is True:
                    _count(self.event_counts, s.name, ei, s.symbol.name, "executed")
                elif "error" in rec:
                    _count(self.event_counts, s.name, ei, s.symbol.name, "order_error")
                else:
                    _count(self.event_counts, s.name, ei, s.symbol.name, "refused")
                    _count(self.event_counts, s.name, ei, s.symbol.name, "refused:" + _reason_key(rec.get("why")))
                if self.on_signal:
                    try:
                        await _maybe_await(self.on_signal(rec))
                    except Exception as e:
                        log.error("signal hook failed for %s: %s", key, e)
                results.append(rec)
        return results
