"""Sizing stop (plan 6.4), shared by the strategies and the ladder feed. Pure."""
from __future__ import annotations

import math


def sizing_stop(entry: float, htf_low: float | None, atr_value: float | None, atr_mult: float = 1.0,
                buffer_pct: float = 0.05) -> float | None:
    """max(atr_mult x ATR, (entry - HTF L) + buffer). None (no order) when the ATR or the HTF L is missing."""
    if htf_low is None or atr_value is None or not math.isfinite(atr_value) or atr_value <= 0:
        return None
    htf_stop = (entry - htf_low) + buffer_pct / 100.0 * entry
    return max(atr_mult * atr_value, htf_stop)


def broker_stop(entry: float, htf_low: float, buffer_pct: float = 0.05) -> float:
    """Broker disaster stop: beyond the HTF low by the same buffer the sizing uses (plan 6.4/6.5).
    Equal to entry - the structure term of sizing_stop, so the lots are sized to this stop's distance.
    Placed exactly on the low, an ordinary wick through the structure closes the trade (DISASTER)."""
    return htf_low - buffer_pct / 100.0 * entry


def stop_levels(htf_low: float | None, atr_value: float | None, sl_mult: float, broker_mult: float):
    """Owner rule (2026-12-12). The stop-loss level is the HTF low minus sl_mult x ATR. The broker level is the stop-loss
    level minus broker_mult x ATR, so it always sits below the stop-loss level. ATR gives the buffer, because the size
    of the bar that closes the OCL is not known in advance. Returns (sl, broker) or None when an input is missing."""
    if htf_low is None or atr_value is None or not math.isfinite(atr_value) or atr_value <= 0:
        return None
    if not (math.isfinite(sl_mult) and math.isfinite(broker_mult)) or sl_mult < 0 or broker_mult < 0:
        return None
    sl = float(htf_low) - sl_mult * atr_value
    return sl, sl - broker_mult * atr_value



# ---- SELL mirror (plan rev 2, D1, D-B): explicit formulas, no sign flips. A buffer is + buffer% * |price| for SELL.
# BUY formulas above are unchanged; the side defaults to BUY so existing callers keep their numbers.

def stop_levels_side(side: str, htf_level: float | None, atr_value: float | None, sl_mult: float, broker_mult: float):
    """BUY: sl = htf_low - sl_mult*ATR, broker = sl - broker_mult*ATR. SELL: the same with the HTF high, going up."""
    if side == "SELL":
        if htf_level is None or atr_value is None or not math.isfinite(atr_value) or atr_value <= 0:
            return None
        if not (math.isfinite(sl_mult) and math.isfinite(broker_mult)) or sl_mult < 0 or broker_mult < 0:
            return None
        sl = float(htf_level) + sl_mult * atr_value
        return sl, sl + broker_mult * atr_value
    return stop_levels(htf_level, atr_value, sl_mult, broker_mult)


def sizing_stop_side(side: str, entry: float, htf_level: float | None, atr_value: float | None, atr_mult: float = 1.0,
                     buffer_pct: float = 0.05) -> float | None:
    """BUY: max(atr_mult*ATR, (entry - HTF L) + buffer). SELL: max(atr_mult*ATR, (HTF H - entry) + buffer*|entry|)."""
    if side == "SELL":
        if htf_level is None or atr_value is None or not math.isfinite(atr_value) or atr_value <= 0:
            return None
        htf_stop = (float(htf_level) - entry) + buffer_pct / 100.0 * abs(entry)
        return max(atr_mult * atr_value, htf_stop)
    return sizing_stop(entry, htf_level, atr_value, atr_mult, buffer_pct)


def broker_stop_side(side: str, entry: float, htf_level: float, buffer_pct: float = 0.05) -> float:
    """BUY: htf_low - buffer. SELL: htf_high + buffer*|entry| (beyond the high, on the losing side)."""
    if side == "SELL":
        return htf_level + buffer_pct / 100.0 * abs(entry)
    return broker_stop(entry, htf_level, buffer_pct)
