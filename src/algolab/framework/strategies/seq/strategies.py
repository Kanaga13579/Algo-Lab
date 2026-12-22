"""The five seq_* strategies (plan 6.3): BUY and SELL entries from the sequence engine (sequence.py).

Each strategy is one setup kind. The Bot calls signal_frames() with the HTF, MTF and LTF frames (each with a
still-forming last row). Every entry runs through the ladder (ladder_feed.newest_orders): the ladder book sizes
the lots, and the broker disaster stop sits beyond the HTF swing low. Without a ladder context there is no signal.

signal_frames() is pure: no orders, no network, no file writes.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd

from algolab.backtest.engine import atr as atr_series
from algolab.framework.strategies.indicators.hm import hm_direction_cached
from algolab.framework.strategies.multi import MultiTimeframeStrategy, closed
from algolab.framework.strategies.ladder.book import LotSpec
from algolab.framework.strategies.seq import funnel as F
from algolab.framework.strategies.seq import sequence as Q
from algolab.framework.order_guard import stale_stop
from algolab.framework.strategies.seq.cycle import census_mtf, mtf_cons_touch_time, mtf_touch
from algolab.framework.strategies.seq.ladder_feed import newest_orders


@dataclass
class LadderContext:
    """Per-run inputs the runner gives a seq strategy: account equity, the symbol's broker spec, and the
    personal settings. Set by the runner, never by config files the strategy reads itself (strategies stay pure)."""
    equity: float
    spec: LotSpec
    allocation_pct: float
    atr_multiplier: float                    # THE one ATR multiplier: sizing stop and trail (protect.atr_multiplier)
    target_rr: Optional[float]               # aggressive MTF entries exit at this RR (personal target_rr; None = refused)
    trail_enabled: bool                      # conservative MTF entries exit on the trail (protect.atr_trail_enabled)
    aggressive_share: float = 0.60
    loss_ceiling: float = 0.005
    per_order_cap: float = 0.004
    buffer_room: Optional[float] = None


@dataclass
class AtrCache:
    """ATR by bar time for one symbol, one LTF and one period. Valid for the whole run that owns it: the same
    bar time must mean the same bar. Owned by whoever builds the strategies (the runner), so a new run starts empty."""
    by_time: dict = field(default_factory=dict)
    last: object = None                      # newest bar time already in by_time


def _incremental_atr(frame: pd.DataFrame, cache: "AtrCache", n: int) -> dict:
    """ATR by bar time for a closed frame, computed only for bars newer than cache.last (plan rev 2, Phase 2).
    Uses the tail of n+1 bars before the new ones, so the values equal a full recompute. Bars with no full ATR yet
    (NaN) are not cached, so they are computed again once their history is there."""
    if len(frame.index) == 0:
        return cache.by_time
    fresh_from = 0 if cache.last is None else int(frame.index.searchsorted(cache.last, side="right"))
    if fresh_from < len(frame.index):
        start = max(fresh_from - n - 1, 0)
        vals, pos = _atr_tail_numpy(frame, start, n)
        keep = pos >= fresh_from
        times = frame.index[pos[keep]]
        cache.by_time.update({t: float(v) for t, v in zip(times, vals[keep])})
        cache.last = frame.index[-1]
    return cache.by_time


def _atr_tail_numpy(frame: pd.DataFrame, start: int, n: int):
    """Simple-average ATR (same definition as backtest.engine.atr) for frame rows start.. end, in numpy.
    Returns (values, row positions) for the rows that have a full n-bar window inside this tail. The true range of
    the first row of the tail has no previous close here, so it is not used for any window that is returned
    (the callers pass one bar more than the bars they keep). Avoids pandas overhead on each small call."""
    h = frame["high"].to_numpy(dtype=float)[start:]
    lo = frame["low"].to_numpy(dtype=float)[start:]
    c = frame["close"].to_numpy(dtype=float)[start:]
    m = len(c)
    if m < n + 1:
        return np.empty(0), np.empty(0, dtype=int)
    prev_c = np.empty(m)
    prev_c[0] = np.nan
    prev_c[1:] = c[:-1]
    tr = np.fmax(h - lo, np.fmax(np.abs(h - prev_c), np.abs(lo - prev_c)))   # fmax ignores NaN, as pandas max does
    windows = np.lib.stride_tricks.sliding_window_view(tr, n)                 # window k covers rows k..k+n-1
    vals = windows.mean(axis=1)
    rows = np.arange(n - 1, m) + start                                         # frame row where each window ends
    return vals, rows


NO_SELL_PATH = "fail_kind_no_sell_path"   # block reason of the FAIL kinds (plan rev 3)


def _count_gated_leaves(kind: str, mtf: pd.DataFrame, htf: pd.DataFrame, ltf: pd.DataFrame, reason: str) -> None:
    """Reporting only. The order path does not run on a bar that a gate blocks, so an LTF leaf that touches on that bar
    would never get an outcome. When the funnel is collecting, look at the leaves that touch on the newest bar and record
    the gate that stopped them: each leaf still gets exactly one outcome. Decisions are unchanged."""
    if not F.active():
        return
    from algolab.framework.strategies.seq import cycle as _C
    from algolab.framework.strategies.seq.ladder_feed import _leaf_marker, TOUCH_EVENT
    with _C.isolated_ltf_state():                         # the live LTF state is not touched by this diagnostic
        ev = _C.run(kind, mtf, htf, ltf)
    if ev is None:
        return
    for cyc in ev.cycles:
        for name, ocl_id, price, t in cyc.events:
            if name in TOUCH_EVENT:
                _leaf_marker(True, cyc, name, ocl_id)(f"gate_{reason}")   # first sighting only (see _leaf_marker)


class SeqStrategy(MultiTimeframeStrategy):
    """Base for the seq_* strategies. Subclasses set `name` and `kind`."""

    kind: str = ""

    def __init__(self, symbol, htf: str = "H1", mtf: str = "M15", ltf: str = "M5", count: int = 300,
                 atr_period: int = 14, sizing_stop_buffer_pct: float = 0.05,
                 hm_rsi_period: int = 9, hm_ema_period: int = 3, hm_gate: bool = True,
                 htf_sweep_gate: bool = True, catch_up_bars: int = 1,
                 catch_up_max_atr: float = 0.5, sl_atr_mult: float = 0.5, broker_atr_mult: float = 1.0, **extra):
        super().__init__(symbol, ltf, count, htf=htf, mtf=mtf, ltf=ltf, atr_period=atr_period,
                         sizing_stop_buffer_pct=sizing_stop_buffer_pct, **extra)
        self.timeframes = (htf, mtf, ltf)          # the LAST name (ltf) is the bar identity for the Bot
        self.htf, self.mtf, self.ltf = htf, mtf, ltf
        self.atr_period = int(atr_period)
        self.sizing_stop_buffer_pct = float(sizing_stop_buffer_pct)
        self.hm_rsi_period = int(hm_rsi_period)     # Hilega-Milega gate (same defaults as the scanner)
        self.hm_ema_period = int(hm_ema_period)
        # On/off switch for the Hilega-Milega momentum check on the MTF (owner, 2026-12-16, Trade setup). True = the
        # check is applied (the default, and the behaviour before the switch existed). Only a real bool is accepted.
        if not isinstance(hm_gate, bool):
            raise ValueError(f"hm_gate must be true or false, got {hm_gate!r}")
        self.hm_gate = hm_gate
        # HTF sweep switch (owner, 2026-12-16, Trade setup). True = the sweep rule applies (the default and the
        # behaviour before the switch). False = the HTF OCL search starts at the MTF touch. Only a real bool is accepted.
        if not isinstance(htf_sweep_gate, bool):
            raise ValueError(f"htf_sweep_gate must be true or false, got {htf_sweep_gate!r}")
        self.htf_sweep_gate = htf_sweep_gate
        self.catch_up_bars = int(catch_up_bars)     # newest closed bar plus this many - 1 earlier bars (audit 2026-12-12)
        self.catch_up_max_atr = float(catch_up_max_atr)
        self.sl_atr_mult = float(sl_atr_mult)            # stop-loss level: HTF low minus this x ATR (owner, 2026-12-12)
        self.broker_atr_mult = float(broker_atr_mult)    # broker level: stop-loss level minus this x ATR
        self.entries = 0
        self.exits = 0
        self.ladder: LadderContext | None = None     # set by the runner; None = no signal (fail closed)
        self.atr_cache = AtrCache()                  # the runner may share one across the strategy objects it builds
        self.htf_atr_cache = AtrCache()              # HTF ATR, same rule; the runner shares it per (symbol, htf, period)

    @property
    def needs_frames(self) -> bool:
        """True for every seq kind. The FAIL kinds are BUY setups (owner, 2026-12-15): they use the same BUY funnel
        as seq_engulfing and seq_ocl. No SELL order is built for any kind (see _ladder_signals)."""
        return True

    def signal_frames(self, frames: dict[str, pd.DataFrame]) -> dict | list | None:
        F.hit("bars_evaluated")
        htf = closed(frames[self.htf])
        mtf = closed(frames[self.mtf])
        ltf = closed(frames[self.ltf])
        if self.ladder is None:                        # no ladder context: no sizing config, no signal (fail closed)
            F.block("no_ladder")
            return None
        return self._ladder_signals(htf, mtf, ltf)

    def _ladder_signals(self, htf: pd.DataFrame, mtf: pd.DataFrame, ltf: pd.DataFrame) -> list:
        """One BUY per order the ladder places on the newest closed LTF bar. Empty list = nothing (fail closed).
        The broker stop is the HTF L (plan 6.5); the lots come from the ladder book."""
        census_mtf(self.kind, mtf)            # report counts only: runs before every gate (no decision changes)
        side = Q.side_of(self.kind)           # BUY or SELL (plan rev 2, Step 4b)
        lc = self.ladder
        # Every order built here is a BUY (the orders list below hard-codes side BUY). There is no SELL path, so no
        # SELL order can come out of this function for any kind.
        got = mtf_touch(self.kind, mtf)
        if got is None:
            F.block("no_mtf_setup")
            _count_gated_leaves(self.kind, mtf, htf, ltf, "no_mtf_setup")   # reporting only: older setups can still touch
            return []
        F.hit("mtf_setup_ok")
        F.unique_hit("mtf_setup_ok", got[0])          # one event per MTF setup: keyed by its touch time
        cons_t = mtf_cons_touch_time(self.kind, mtf, got[0], got[1]) if F.active() else None
        if cons_t is not None and cons_t <= ltf.index[-1]:
            F.hit("mtf_conservative_touch")           # the MTF conservative level touched (before HTF/HM gates)
            F.unique_hit("mtf_conservative_touch", got[0])
        if self.hm_gate and not self.hm_confirms(side, mtf):   # Hilega-Milega gate (MTF only), when switched on
            F.block("hm_not_confirmed")
            _count_gated_leaves(self.kind, mtf, htf, ltf, "hm_not_confirmed")   # reporting only (see below)
            return []
        F.hit("mtf_hm_ok")
        F.unique_hit("mtf_hm_ok", got[0])
        touch_time = got[0]
        atr_by_time = self._atr_map(ltf)
        htf_atr = self._htf_atr_map(htf)
        orders = newest_orders(self.kind, mtf, htf, ltf, equity=lc.equity, spec=lc.spec,
                               allocation_pct=lc.allocation_pct, aggressive_share=lc.aggressive_share,
                               loss_ceiling=lc.loss_ceiling, per_order_cap=lc.per_order_cap,
                               buffer_room=lc.buffer_room, atr_by_time=atr_by_time, sweep=self.htf_sweep_gate,
                               atr_mult=lc.atr_multiplier, buffer_pct=self.sizing_stop_buffer_pct,
                               sl_atr_mult=self.sl_atr_mult, broker_atr_mult=self.broker_atr_mult,
                               htf_atr_by_time=htf_atr,
                               target_rr=lc.target_rr, trail_enabled=lc.trail_enabled,
                               catch_up_bars=self.catch_up_bars, catch_up_max_atr=self.catch_up_max_atr)
        # Fail closed (2026-12-18): an order whose stop is not below its entry is never built.
        kept = []
        for o in orders:
            sl_level = (o.price - o.stop if side == "BUY" else o.price + o.stop) if o.stop else None
            if stale_stop(side, o.price, sl_level):
                F.block("stale_stop")
                continue
            kept.append(o)
        orders = kept
        F.hit("orders_emitted", len(orders))
        for o in orders:
            F.unique_hit("orders_emitted", f"{o.ocl_id}|{o.price}")
        return [{"side": side, "entry": o.price, "lots": o.lots,
                 "sl": (o.price - o.stop if side == "BUY" else o.price + o.stop) if o.stop else None, "tp": 0.0,
                 "htf_low": o.htf_low, "sizing_stop": o.stop, "atr": atr_by_time.get(ltf.index[-1]),
                 "trigger_time": str(ltf.index[-1]), "pattern": self.kind, "ocl_id": o.ocl_id, "ladder": True,
                 "atr_period": self.atr_period, "tier": o.tier, "htf": self.htf,
                 "order_key": f"{o.ocl_id}|{o.price:.6f}", "attr": o.attr,
                 "group_id": f"{self.name}|{self.symbol.name}|{touch_time}|{o.tier}", "ltf": self.ltf}
                for o in orders]

    def hm_confirms(self, side: str, mtf: pd.DataFrame) -> bool:
        """Hilega-Milega directional confirmation on the MTF closed bars only: bullish (RSI above its EMA) for a
        BUY, bearish for a SELL. Empty or undefined HM = no confirmation (fail closed). No HTF or LTF check."""
        want = 1 if side == "BUY" else -1
        if len(mtf) == 0:
            return False
        direction = hm_direction_cached(mtf["close"].to_numpy(), self.hm_rsi_period, self.hm_ema_period)
        return int(direction[-1]) == want

    def _htf_atr_map(self, htf: pd.DataFrame) -> dict:
        """HTF ATR by HTF bar time (owner, 2026-12-12: the stop buffer uses the HTF ATR). Causal rolling mean, so a
        bar's value uses only that bar and the ones before it. NaN (no full history yet) is left out.
        Incremental (plan rev 2, Phase 2): the same cache rule as the LTF map, so only new HTF bars are computed."""
        return _incremental_atr(htf, self.htf_atr_cache, self.atr_period)

    def _atr_map(self, ltf: pd.DataFrame) -> dict:
        """ATR by LTF bar time, from self.atr_cache. The ATR at a bar uses only that bar and the ones before it, so
        a value, once computed, never changes. Only the bars newer than the last ones cached are computed, on a
        tail that holds the atr_period bars before them: the result is the same as computing the whole series.
        Bars that have no full ATR yet (NaN) are not cached, so they are computed again once their history is there."""
        return _incremental_atr(ltf, self.atr_cache, self.atr_period)

    def signal(self, df: pd.DataFrame) -> dict | None:
        raise TypeError(f"{type(self).__name__} needs three timeframes; the Bot calls signal_frames()")

    # ---- lifecycle hooks: counters only, nothing that changes a decision ----

    def state(self) -> dict:
        return {"entries": self.entries, "exits": self.exits}

    def restore(self, saved: dict) -> None:
        self.entries = int((saved or {}).get("entries", 0))
        self.exits = int((saved or {}).get("exits", 0))

    def on_entry(self) -> None:
        self.entries += 1

    def on_exit(self, reason: str, price: float) -> None:
        self.exits += 1


class SeqEngulfing(SeqStrategy):
    name = "seq_engulfing"
    kind = "egpattern_open"


class SeqEngulfingFail(SeqStrategy):
    name = "seq_engulfing_fail"
    kind = "egpattern_body"


class SeqOcl(SeqStrategy):
    name = "seq_ocl"
    kind = "ocl_key"


class SeqOclSellFailTop(SeqStrategy):
    name = "seq_ocl_sell_fail_top"
    kind = "ocl_top"


class SeqOclSellFailBottom(SeqStrategy):
    name = "seq_ocl_sell_fail_bottom"
    kind = "ocl_bottom"


class SeqEngulfingSell(SeqStrategy):
    name = "seq_engulfing_sell"
    kind = "egpattern_open_sell"


class SeqOclSell(SeqStrategy):
    name = "seq_ocl_sell"
    kind = "ocl_key_sell"


class SeqEngulfingFailSell(SeqStrategy):
    name = "seq_engulfing_fail_sell"
    kind = "egpattern_body_sell"


class SeqOclBuyFailTop(SeqStrategy):
    name = "seq_ocl_buy_fail_top"
    kind = "ocl_top_sell"


class SeqOclBuyFailBottom(SeqStrategy):
    name = "seq_ocl_buy_fail_bottom"
    kind = "ocl_bottom_sell"


# BUY types first, then the five SELL-only types (plan rev 2, Step 4). All five SELL types are disabled in
# config/framework.json until the SELL cycle is mirrored and validated.
STRATEGY = [SeqEngulfing, SeqEngulfingFail, SeqOcl, SeqOclSellFailTop, SeqOclSellFailBottom,
            SeqEngulfingSell, SeqOclSell, SeqEngulfingFailSell, SeqOclBuyFailTop, SeqOclBuyFailBottom]
