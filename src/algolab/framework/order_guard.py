"""Fail-closed stop check for every order (owner, 2026-12-18).

A BUY stop must be below the entry price, and a SELL stop above it. A stop on the wrong side is an order the broker
will refuse ("invalid stop") or, worse, one that is already past its stop when it is sent. Such an order is refused
before it reaches the broker or the replay adapter. A missing, non-numeric or NaN stop or entry is refused too."""
from __future__ import annotations

import math


def stale_stop(side: str, entry, stop) -> bool:
    """True when the order must be refused: the stop is on the wrong side of the entry, or a value is unusable."""
    try:
        e = float(entry)
        s = float(stop)
    except (TypeError, ValueError):
        return True
    if not (math.isfinite(e) and math.isfinite(s)) or e <= 0:
        return True
    if side == "BUY":
        return s >= e
    if side == "SELL":
        return s <= e
    return True                                  # an unknown side is refused as well
