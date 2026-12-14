"""Planned risk in account currency: the one unit of R, shared by the live journal and the replay (plan rev 2, Phase 1).

R of a closed trade = realised P&L / planned risk. The planned risk is the loss at the stop when the trade was
opened: |entry - stop| x lots x contract size x quote-to-account rate. Pure: no broker or file access.
"""
from __future__ import annotations

import math


def planned_risk_money(entry: float, stop: float, lots: float, contract_size: float,
                       rate: float | None) -> float | None:
    """Account-currency loss planned at the stop. None when any input is unknown (fail closed: no R)."""
    values = (entry, stop, lots, contract_size, rate)
    if any(v is None for v in values):
        return None
    try:
        vals = [float(v) for v in values]
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in vals):
        return None
    e, s, lot, size, r = vals
    return abs(e - s) * lot * size * r


def r_multiple(pnl: float | None, risk: float | None) -> float | None:
    """P&L in units of the planned risk. None when either is unknown or the risk is not positive."""
    if pnl is None or risk is None:
        return None
    risk = float(risk)
    if not math.isfinite(risk) or risk <= 0:
        return None
    return float(pnl) / risk
