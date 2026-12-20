"""Fail-closed stop checks for every order (owner, 2026-12-18; two-case rule approved in Step 3).

Three checks, all pure, run before the broker or the replay adapter sees an order:

1. stale_stop(side, entry, stop): the stop is on the wrong side of the ENTRY price (BUY stop must be below entry,
   SELL stop above). Unusable values are refused.

2. crossed_market(side, stop, bid, ask): the stop is on the wrong side of the QUOTE that closes the position.
   A BUY closes at the bid, so its protective stop must be below the bid. A SELL closes at the ask (D5), so its
   stop must be above the ask. Used for the initial stop at send, and for a moved (breakeven or trailed) stop.

3. moved_stop_action(side, stop, bid, ask): for a stop that has already moved, returns "SL" when it has crossed the
   market, meaning the position must be closed at market with reason SL. Otherwise None.

Initial stop (approved): BUY needs stop < entry and stop < bid; SELL needs stop > entry and stop > ask.
Moved stop (approved):   BUY needs stop < bid (else market close, reason SL); SELL needs stop > ask (else the same).
"""
from __future__ import annotations

import math

BUY = "BUY"
SELL = "SELL"


def _usable(*values) -> bool:
    try:
        return all(v is not None and math.isfinite(float(v)) for v in values)
    except (TypeError, ValueError):
        return False


def stale_stop(side: str, entry, stop) -> bool:
    """True when the order must be refused: the stop is on the wrong side of the entry, or a value is unusable."""
    try:
        e = float(entry)
        s = float(stop)
    except (TypeError, ValueError):
        return True
    if not (math.isfinite(e) and math.isfinite(s)) or e <= 0:
        return True
    if side == BUY:
        return s >= e
    if side == SELL:
        return s <= e
    return True                                  # an unknown side is refused as well


def crossed_market(side: str, stop, bid, ask) -> bool:
    """True when the stop is on the wrong side of the quote that closes the position (or a value is unusable).
    BUY: stop must be below the bid. SELL: stop must be above the ask."""
    if side not in (BUY, SELL) or not _usable(stop, bid, ask):
        return True
    s, b, a = float(stop), float(bid), float(ask)
    if b <= 0 or a <= 0 or a < b:
        return True
    if side == BUY:
        return not s < b
    return not s > a


def moved_stop_action(side: str, stop, bid, ask):
    """For a breakeven or trailed stop: "SL" (close at market now, reason SL) when it has crossed the market, else None."""
    return "SL" if crossed_market(side, stop, bid, ask) else None
