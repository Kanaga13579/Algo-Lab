"""One position group per MTF cycle (plan 6.6). Pure: no broker calls. The bot or the position manager
sends the orders this module decides on.

- Children are the filled entries of the cycle. Average entry is their quantity-weighted mean.
- Stop: the HTF low, shared by the group. Conservative touches do not move it.
- Breakeven at breakeven_rr x R (R = average - HTF L). Once armed, the stop moves to the cost-adjusted average.
- Trail: only after breakeven, highest close since arming - atr_multiplier x ATR, never below the stop, only up.
  This follows plan 6.6 ("trail moves only after breakeven"). protect.Trade computes its trail earlier, so the
  group differs from the single-trade rule on purpose.
- Target: average + target_rr x R, intrabar. A null target_rr leaves the trail as the exit.
- Stop-out (close below the stop, or below the trail) closes the whole group and cancels pending children.
- No exit rule (null target_rr and trail disabled) refuses the group: it raises (fail closed).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from algolab.framework.protect import Protection
from algolab.framework.strategies.seq import funnel as F

_PRICE_EPS = 1e-9   # float noise at the trigger price; far below any tick

# Exit rule of a group, by its MTF entry tier (plan item: MTF entry-tier exit rule):
#   fixed_rr: an aggressive MTF entry. Closes only at the fixed RR target, or at the soft stop. No breakeven, no trail.
#   trail:    a conservative MTF entry. The bot-managed trail (after breakeven) is the exit. No fixed target.
#   legacy:   a group recorded before the tier existed. Keeps its previous rule (target if set, plus the trail).
EXIT_FIXED_RR = "fixed_rr"
EXIT_TRAIL = "trail"
EXIT_LEGACY = "legacy"
EXIT_MODES = (EXIT_FIXED_RR, EXIT_TRAIL, EXIT_LEGACY)


def _count_exit(g, reason: str) -> None:
    """Gate-funnel exit counts (no-op outside a collector). TP on a fixed-RR group is an aggressive target hit;
    TRAIL with the trail above the average entry is a conservative trail exit in profit; SL is the HTF stop-out."""
    if not F.active():
        return
    if reason == "TP" and g.exit_mode == EXIT_FIXED_RR:
        F.hit("aggressive_target_hit")
    elif reason == "TRAIL" and g.exit_mode != EXIT_FIXED_RR:
        avg = g.average_entry
        if avg is not None and g.trail is not None and g.trail > avg:
            F.hit("conservative_trailed_target_hit")
    elif reason == "SL":
        F.hit("stopout_htf_ocl")


@dataclass
class Child:
    ticket: int
    lots: float
    price: float
    stop: Optional[float] = None     # the broker stop this child was sent with (audit A6: planned risk uses it)


@dataclass
class PositionGroup:
    group_id: str
    symbol: str
    htf_low: float
    protection: Protection
    target_rr: Optional[float] = None
    pip: float = 0.0
    ltf: str = "M5"
    atr_period: int = 14
    children: list = field(default_factory=list)
    pending_lots: float = 0.0
    cancelled_lots: float = 0.0
    closed_lots: float = 0.0
    stop: float = 0.0
    be_armed: bool = False
    best_close: Optional[float] = None      # None = not armed yet (D-E: 0.0 was a marker; prices are never 0)
    trail: Optional[float] = None
    closed: bool = False
    exit_mode: str = EXIT_LEGACY
    # Stop rule (owner, 2026-12-17): the HTF low is invalidated only when an HTF candle CLOSES below it. A closed LTF
    # bar, or a wick, does not stop the group. htf=None is a group saved before this rule: it keeps the old LTF close.
    htf: Optional[str] = None
    last_stop_bar: Optional[str] = None      # the HTF bar (ISO time) last checked against the stop
    side: str = "BUY"                       # SELL mirror (plan rev 2). htf_low holds the HTF HIGH for a SELL group.

    def __post_init__(self) -> None:
        if self.side not in ("BUY", "SELL"):
            raise ValueError(f"unknown side {self.side!r}")
        if self.exit_mode not in EXIT_MODES:
            raise ValueError(f"unknown exit_mode {self.exit_mode!r}")
        if self.exit_mode == EXIT_FIXED_RR and self.target_rr is None:
            raise ValueError("fixed-RR exit needs target_rr (fail closed)")
        if self.exit_mode == EXIT_TRAIL and not self.protection.atr_trail_enabled:
            raise ValueError("trail exit needs the ATR trail enabled (fail closed)")
        if self.target_rr is None and not self.protection.atr_trail_enabled:
            raise ValueError("no exit rule: set target_rr or enable the ATR trail (fail closed)")
        if self.target_rr is not None and self.target_rr < 0:
            raise ValueError("target_rr must be >= 0")
        if self.htf_low <= 0:
            raise ValueError("htf_low must be > 0")
        if self.protection.round_trip_cost_pips is not None and self.pip <= 0:
            raise ValueError("pip size is required when round_trip_cost_pips is set")
        self.stop = self.htf_low

    # ---- position ----

    @property
    def open_lots(self) -> float:
        return round(sum(c.lots for c in self.children), 8)

    @property
    def average_entry(self) -> Optional[float]:
        lots = self.open_lots
        if lots <= 0:
            return None
        return sum(c.lots * c.price for c in self.children) / lots

    @property
    def risk(self) -> Optional[float]:
        avg = self.average_entry
        if avg is None:
            return None
        if self.side == "SELL":
            return None if avg >= self.htf_low else self.htf_low - avg      # htf_low = HTF high for a SELL
        return None if avg <= self.htf_low else avg - self.htf_low

    @property
    def planned_loss_distance(self) -> Optional[float]:
        """Sum over the open children of lots x (entry - broker stop), in price x lots. This is the planned stop
        risk (audit A6): the broker stop sits beyond the HTF low, so the HTF-low distance understates it. None when a
        child has no stop or a stop that is not below its entry (a BUY): the risk is unknown (fail closed)."""
        total = 0.0
        for c in self.children:
            if c.stop is None:
                return None
            if self.side == "SELL":
                if not c.stop > c.price:
                    return None
                total += c.lots * (c.stop - c.price)
            else:
                if not c.stop < c.price:
                    return None
                total += c.lots * (c.price - c.stop)
        return total

    @property
    def target(self) -> Optional[float]:
        r = self.risk
        if self.target_rr is None or r is None:
            return None
        if self.side == "SELL":
            return self.average_entry - self.target_rr * r
        return self.average_entry + self.target_rr * r

    @property
    def be_trigger(self) -> Optional[float]:
        r = self.risk
        if r is None:
            return None
        if self.side == "SELL":
            return self.average_entry - self.protection.breakeven_rr * r
        return self.average_entry + self.protection.breakeven_rr * r

    def _be_floor(self) -> float:
        avg = self.average_entry
        p = self.protection
        sign = -1.0 if self.side == "SELL" else 1.0          # the floor sits on the profit side of the average
        if p.round_trip_cost_pips is not None:
            return avg + sign * p.round_trip_cost_pips * self.pip
        return avg + sign * abs(avg) * p.round_trip_cost_pct / 100.0

    # ---- orders ----

    def request(self, lots: float) -> None:
        """A child was sent but is not yet filled. Stop-out cancels whatever is still pending."""
        if self.closed:
            raise RuntimeError("group is closed")
        if lots <= 0:
            raise ValueError("requested lots must be > 0")
        self.pending_lots = round(self.pending_lots + lots, 8)

    def add_fill(self, ticket: int, lots: float, price: float, stop: Optional[float] = None) -> None:
        if self.closed:
            raise RuntimeError("group is closed")
        if lots <= 0 or price <= 0:
            raise ValueError("fill needs lots > 0 and price > 0")
        self.children.append(Child(ticket=ticket, lots=float(lots), price=float(price),
                                   stop=None if stop is None else float(stop)))
        self.pending_lots = max(0.0, round(self.pending_lots - lots, 8))

    # ---- exits ----

    def _close_all(self, reason: str) -> str:
        _count_exit(self, reason)                 # before the lots change: average_entry reads the open children
        self.closed_lots = self.open_lots
        self.cancelled_lots = self.pending_lots
        self.pending_lots = 0.0
        self.closed = True
        return reason

    def reopen(self, pending_restored: bool = True) -> None:
        """A broker close failed: the children are still open, so the group must stay open (fail closed)."""
        if not self.closed:
            return
        self.closed = False
        self.closed_lots = 0.0
        if pending_restored:
            self.pending_lots = round(self.pending_lots + self.cancelled_lots, 8)
        self.cancelled_lots = 0.0

    def intrabar_exit(self, high: float, low: float) -> Optional[str]:
        """Target only: a high that reaches the target closes the group. Stop-out is checked on closed bars."""
        if self.open_lots <= 0 or self.closed:
            return None
        if self.target is not None and self._reached_target(high, low):
            return self._close_all("TP")
        return None

    def _reached_target(self, high: float, low: float) -> bool:
        if self.side == "SELL":
            return low - _PRICE_EPS <= self.target
        return high + _PRICE_EPS >= self.target

    def on_closed_bar(self, *, high: float, close: float, atr: Optional[float],
                      stop_close: Optional[float] = None, stop_bar: Optional[str] = None,
                      low: Optional[float] = None) -> Optional[str]:
        """stop_close / stop_bar: the close and time of the newest CLOSED HTF bar (None when no new HTF bar has closed).
        For a group with an HTF timeframe the stop is checked only against those (owner rule 2026-12-17). SELL mirrors
        every rule: stop-out above the stop, breakeven armed on a low, trail on the lowest close, trail = best + mult*ATR.
        `low` is required for a SELL (fail closed)."""
        if self.open_lots <= 0 or self.closed:
            return None
        sell = self.side == "SELL"
        if sell and low is None:
            raise ValueError("a SELL group needs the bar low on closed bars (fail closed)")
        if self.htf is not None:
            if stop_bar is not None and stop_bar != self.last_stop_bar:
                self.last_stop_bar = stop_bar
                if stop_close is not None and ((stop_close > self.stop) if sell else (stop_close < self.stop)):
                    return self._close_all("SL")
        elif (close > self.stop) if sell else (close < self.stop):       # legacy group: unchanged for BUY
            return self._close_all("SL")
        if self.exit_mode == EXIT_FIXED_RR:
            return None                       # fixed target only: no breakeven, no trail
        if self.trail is not None and ((close > self.trail) if sell else (close < self.trail)):
            return self._close_all("TRAIL")
        if self.be_trigger is not None:
            armed_now = (low - _PRICE_EPS <= self.be_trigger) if sell else (high + _PRICE_EPS >= self.be_trigger)
            if not self.be_armed and armed_now:
                self.be_armed = True
                self.stop = min(self.stop, self._be_floor()) if sell else max(self.stop, self._be_floor())
        if self.best_close is None:
            self.best_close = self.average_entry
        self.best_close = min(self.best_close, close) if sell else max(self.best_close, close)
        p = self.protection
        if self.be_armed and p.atr_trail_enabled and atr is not None and atr > 0:
            if sell:
                candidate = self.best_close + p.atr_multiplier * atr      # no clamp (D-E)
                new_trail = min(candidate, self.stop, self.htf_low)
                if self.trail is None or new_trail < self.trail:
                    self.trail = new_trail
            else:
                candidate = self.best_close - p.atr_multiplier * atr      # no clamp (D-E): htf_low > 0 keeps the result
                new_trail = max(candidate, self.stop, self.htf_low)
                if self.trail is None or new_trail > self.trail:
                    self.trail = new_trail
        return None

    # ---- persistence: the runner stores groups between cycles (a new Bot is built every cycle) ----

    def to_dict(self) -> dict:
        return {"group_id": self.group_id, "symbol": self.symbol, "htf_low": self.htf_low,
                "protection": self.protection.to_dict(), "target_rr": self.target_rr, "pip": self.pip,
                "ltf": self.ltf, "atr_period": self.atr_period,
                "children": [{"ticket": c.ticket, "lots": c.lots, "price": c.price, "stop": c.stop}
                             for c in self.children],
                "pending_lots": self.pending_lots, "cancelled_lots": self.cancelled_lots,
                "closed_lots": self.closed_lots, "stop": self.stop, "be_armed": self.be_armed, "side": self.side,
                "best_close": self.best_close, "trail": self.trail, "closed": self.closed,
                "exit_mode": self.exit_mode, "htf": self.htf, "last_stop_bar": self.last_stop_bar}

    @classmethod
    def from_dict(cls, d: dict) -> "PositionGroup":
        g = cls(group_id=d["group_id"], symbol=d["symbol"], htf_low=float(d["htf_low"]),
                protection=Protection.from_dict(d["protection"]), target_rr=d.get("target_rr"),
                pip=float(d.get("pip") or 0.0), ltf=d.get("ltf", "M5"), atr_period=int(d.get("atr_period", 14)))
        g.children = [Child(ticket=int(c["ticket"]), lots=float(c["lots"]), price=float(c["price"]),
                            stop=None if c.get("stop") is None else float(c["stop"]))
                      for c in d.get("children", [])]
        g.pending_lots = float(d.get("pending_lots", 0.0))
        g.cancelled_lots = float(d.get("cancelled_lots", 0.0))
        g.closed_lots = float(d.get("closed_lots", 0.0))
        g.stop = float(d.get("stop", g.htf_low))
        g.be_armed = bool(d.get("be_armed", False))
        bc = d.get("best_close")                # stored states from before D-E wrote 0.0 for "not armed"
        g.best_close = None if bc is None or float(bc) == 0.0 else float(bc)
        g.trail = d.get("trail")
        g.closed = bool(d.get("closed", False))
        g.exit_mode = str(d.get("exit_mode", EXIT_LEGACY))
        g.htf = d.get("htf")
        g.last_stop_bar = d.get("last_stop_bar")
        g.side = str(d.get("side", "BUY"))       # groups stored before the SELL mirror are BUY
        return g

