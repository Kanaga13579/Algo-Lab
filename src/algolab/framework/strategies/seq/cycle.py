"""Cycle event generator for the seq_* strategies (plan 6.6 prerequisite: the ladder's event stream).

Port of Algo-Pro cycle.py `run_cycles` (commit 32442ef, the same commit as sequence.py) without its sizing: the
bot's ladder book sizes orders, and this module only emits what happened and when.

Replays the closed-bar history (no state kept between calls):
  MTF setup -> MTF touch -> HTF sweep (once; none for ocl_bottom) -> HTF OCL forms after the sweep and its key is
  touched -> LTF OCL loop after the HTF key touch (aggressive touch, then the conservative touch of the same OCL;
  a close below its low invalidates it and arms the wait for a new LTF OCL below that level)
  -> HTF invalidated (an HTF close below its low): a new HTF OCL must form below that price (no new sweep).
  MTF invalidated (an MTF close below the setup low): the replay ends.

Output: CycleEvents with the tree events (for tree.plan) in time order, and the per-cycle LTF events.
"""
from __future__ import annotations

import hashlib
import logging
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import numpy as np
import pandas as pd

from algolab.framework.strategies.seq import funnel as F
from algolab.framework.strategies.seq import patterns as P
from algolab.framework.strategies.seq import sequence as Q
from algolab.framework.strategies.seq.patterns import _C1_OFFSET, _arrays
from algolab.ops import state as st

log = logging.getLogger(__name__)

NO_SWEEP_KINDS = {"ocl_bottom", "ocl_bottom_sell"}
HIGHER_LEVEL_EVENTS = ("htf_ocl", "htf_cons_touch", "htf_invalidated", "mtf_cons_touch")


@dataclass
class Cycle:
    status: str                      # waiting | open | htf_invalidated | mtf_invalidated
    htf_low: Optional[float]
    htf_key_time: object
    events: List[Tuple] = field(default_factory=list)   # (event, ocl_id, price, time)
    mtf_id: Optional[str] = None     # the MTF setup this HTF OCL belongs to (audit 2026-12-12)
    htf_id: Optional[str] = None     # this HTF OCL's id in the planner


@dataclass
class CycleEvents:
    cycles: List[Cycle]
    tree_events: List[Tuple]         # ("htf_ocl", id, time) etc., ready for tree.plan after sorting


def _breach(c, level, sell: bool) -> bool:
    """A close that breaks a level against its side: BUY below the level, SELL above it (plan rev 2, L1)."""
    return c > level if sell else c < level


def _valid_above_ceiling(key: float, close: float, ceiling: Optional[float]) -> bool:
    """SELL mirror of _valid_below_floor: the key is above the ceiling (the high of the last invalidated OCL), or the
    OCL closes below it."""
    return ceiling is None or key > ceiling or close < ceiling


def _ocl_start(end: int, ocl: dict) -> int:
    return end - _C1_OFFSET[ocl["break"]]


def _scan(mtf: pd.DataFrame, kind: str, end: int, level: float):
    """(touch position, invalidation position or None, pattern_low) of one MTF setup, or None when it is voided or
    not touched yet. Positions are in `mtf`. This is the exact scan; the memo below reuses its answer."""
    pattern_low = setup_low(mtf, kind, end)
    if pattern_low is None:
        return None
    _, mh, ml, mc = _arrays(mtf)
    n_m = len(mtf) - 1
    first = Q.setup_touch_from(mtf, kind, end)
    if first is None:
        return None
    touch = next((k for k in range(first, n_m + 1) if ml[k] <= level <= mh[k]), None)
    if touch is None:
        return None
    sell = Q.side_of(kind) == "SELL"
    inval = next((k for k in range(touch + 1, n_m + 1) if _breach(mc[k], pattern_low, sell)), None)
    return touch, inval, pattern_low


def _setup_record_raw(mtf: pd.DataFrame, kind: str, end: int, level: float):
    """Touch and invalidation of one MTF setup: (touch_time, inval_time or None, pattern_low), or None when the setup
    is voided or was never touched."""
    got = _scan(mtf, kind, end, level)
    if got is None:
        return None
    touch, inval, pattern_low = got
    return mtf.index[touch], (mtf.index[inval] if inval is not None else None), pattern_low


# ---- Incremental touch memo (2026-12-16) -------------------------------------------------------------------------
# A setup's touch and invalidation depend only on the bars from `end - _TOUCH_LOOK` up to the bar where the
# invalidation (or the newest bar, while none is found) is decided. Closed bars never change, so a stored answer
# stays right as long as those same bars are still there. The memo stores a copy of those bars and checks them
# against the current frame before it reuses the answer. It is keyed by the bars themselves, not by timestamps,
# so two symbols or two replays with the same timestamps can never share an entry. While no invalidation is found,
# only the bars added since the last check are scanned.
_TOUCH_MEMO_ON = True
_TOUCH_LOOK = 8                     # the pattern and the confirm read at most this many bars before the setup end
_TOUCH_MEMO: dict = {}              # (kind, level) -> list of entries, most recent last
_TOUCH_MEMO_KEYS_MAX = 4096
_TOUCH_MEMO_PER_KEY = 4


def _setup_record(mtf: pd.DataFrame, kind: str, end: int, level: float):
    if not _TOUCH_MEMO_ON or end < _TOUCH_LOOK:
        return _setup_record_raw(mtf, kind, end, level)
    o, h, l, c = _arrays(mtf)
    n_m = len(mtf) - 1
    lo = end - _TOUCH_LOOK
    fixed_first = kind not in Q.FAIL_KINDS           # the touch can start at end+1 for these kinds only
    sell = Q.side_of(kind) == "SELL"
    key = (kind, float(level))
    entries = _TOUCH_MEMO.get(key, [])
    for n_, ent in enumerate(entries):
        hi = end + ent["hi_rel"]
        if hi > n_m or ent["snap"][0].size != hi - lo + 1:
            continue
        cur = (o[lo: hi + 1], h[lo: hi + 1], l[lo: hi + 1], c[lo: hi + 1])
        if not all(np.array_equal(x, y) for x, y in zip(cur, ent["snap"])):
            continue
        # The same bars: everything decided by them is the same. Only the bars added since are scanned:
        # first for a touch (if none yet), then for the invalidation (if the setup is touched and still open).
        plow = ent["plow"]
        if ent["touch_rel"] is None:
            touch = next((k for k in range(hi + 1, n_m + 1) if l[k] <= level <= h[k]), None)
            if touch is not None:
                ent["touch_rel"] = touch - end
                inv = next((k for k in range(touch + 1, n_m + 1) if _breach(c[k], plow, sell)), None)
                ent["inval_rel"] = (inv - end) if inv is not None else None
        elif ent["inval_rel"] is None:
            inv = next((k for k in range(hi + 1, n_m + 1) if _breach(c[k], plow, sell)), None)
            ent["inval_rel"] = (inv - end) if inv is not None else None
        ent["hi_rel"] = n_m - end
        ent["snap"] = tuple(np.array(a[lo: n_m + 1], copy=True) for a in (o, h, l, c))
        if n_ != len(entries) - 1:                   # most recently used last
            entries.append(entries.pop(n_))
        if ent["touch_rel"] is None:
            return None                              # not touched yet
        touch_t = mtf.index[end + ent["touch_rel"]]
        inval_rel = ent["inval_rel"]
        inval_t = mtf.index[end + inval_rel] if inval_rel is not None else None
        return touch_t, inval_t, plow

    # A new setup: the exact scan (kept identical to _setup_record_raw), then the answer is stored.
    pattern_low = setup_low(mtf, kind, end)
    if pattern_low is None:
        return None
    first = Q.setup_touch_from(mtf, kind, end)
    if first is None:
        return None
    touch = next((k for k in range(first, n_m + 1) if l[k] <= level <= h[k]), None)
    if touch is None and not fixed_first:
        return None                                  # a confirm can still move the start: decided again next time
    inval = None
    if touch is not None:
        inval = next((k for k in range(touch + 1, n_m + 1) if _breach(c[k], pattern_low, sell)), None)
    if len(_TOUCH_MEMO) >= _TOUCH_MEMO_KEYS_MAX:
        _TOUCH_MEMO.clear()
    entries = _TOUCH_MEMO.setdefault(key, [])
    entries.append({"touch_rel": (touch - end) if touch is not None else None,
                    "inval_rel": (inval - end) if inval is not None else None,
                    "plow": pattern_low, "hi_rel": n_m - end,
                    "snap": tuple(np.array(a[lo: n_m + 1], copy=True) for a in (o, h, l, c))})
    del entries[:-_TOUCH_MEMO_PER_KEY]
    if touch is None:
        return None
    return mtf.index[touch], (mtf.index[inval] if inval is not None else None), pattern_low


def _mtf_touch_raw(kind: str, mtf: pd.DataFrame):
    """(touch_time, mtf_inval_time or None, pattern_low) for the newest touched MTF setup, else None."""
    if len(mtf) < 3:
        return None
    for end, level in Q.all_setups(mtf, kind):
        rec = _setup_record(mtf, kind, end, level)
        if rec is not None:
            return rec
    return None


def _mtf_touches_raw(kind: str, mtf: pd.DataFrame) -> list:
    """Every touched MTF setup in the frame, newest first: (touch_time, inval_time or None, pattern_low, end, level).
    Each stays live from its touch until its own invalidation (audit 2026-12-12)."""
    if len(mtf) < 3:
        return []
    out = []
    for end, level in Q.all_setups(mtf, kind):
        rec = _setup_record(mtf, kind, end, level)
        if rec is not None:
            out.append((rec[0], rec[1], rec[2], end, level))
    return out


def setup_low(mtf: pd.DataFrame, kind: str, end: int) -> Optional[float]:
    """Lowest low of the MTF setup candles: the MTF invalidation price. For a SELL kind, the highest high of the setup
    candles (SELL mirror, plan rev 2)."""
    _, mh, ml, _ = _arrays(mtf)
    if Q.side_of(kind) == "SELL":
        if kind in ("egpattern_open_sell", "egpattern_body_sell"):
            return float(max(mh[end - 1], mh[end]))
        if kind in ("ocl_top_sell", "ocl_bottom_sell"):
            fail = P.ocl_fail_top_sell(mtf, end) if kind == "ocl_top_sell" else P.ocl_fail_bottom_sell_level(mtf, end)
            return None if fail is None else float(max(mh[fail["start"]: end + 1]))
        ocl = P.ocl_rrg_sell(mtf, end)
        return None if ocl is None else float(max(mh[_ocl_start(end, ocl): end + 1]))
    if kind in ("egpattern_open", "egpattern_body"):
        return float(min(ml[end - 1], ml[end]))
    if kind in ("ocl_top", "ocl_bottom"):           # owner rule 2026-12-16: the sell-fail OCLs have their own shape
        fail = P.ocl_fail_top(mtf, end) if kind == "ocl_top" else P.ocl_fail_bottom_level(mtf, end)
        if fail is None:
            return None
        return float(min(ml[fail["start"]: end + 1]))
    ocl = P.ocl_rrg(mtf, end)
    if ocl is None:
        return None
    start = _ocl_start(end, ocl)
    return float(min(ml[start: end + 1]))


def _first_sweep_after_raw(htf: pd.DataFrame, touch_time, side: str = "BUY") -> Optional[tuple]:
    """The newest HTF swing (low for BUY, high for SELL) formed before the MTF touch that is broken at or after it:
    (swing_i, sweep_k)."""
    sell = side == "SELL"
    low = htf["high" if sell else "low"].to_numpy(dtype=float)
    # The index is time-ordered, so "index[k] >= touch_time" is "k >= pos". One searchsorted replaces a pandas
    # lookup per candidate (the replay's main cost before this change).
    pos = int(htf.index.searchsorted(touch_time, side="left"))
    # The result is the LARGEST swing index i that has a sweep (the old loop kept overwriting with later i). So the
    # swings are read newest first and the first one with a sweep is the answer: the same pair, found without
    # scanning the older swings (plan rev 3.2, the replay's main scan).
    for i in range(min(pos, len(htf) - 1) - 1, 0, -1):
        got = P._swing_pattern_sell_raw(htf, i) if sell else P.swing_pattern(htf, i)
        if got is None:
            continue
        j, level = got
        first = max(i + 1, j + 1, pos)
        # The first bar from `first` on that wicks through the swing: a SWEEP (under the low for BUY, over the high for
        # SELL). A sweep does not invalidate. Invalidation is a candle CLOSE beyond the level (htf_invalid_time).
        hit = np.flatnonzero((low[first:] > level) if sell else (low[first:] < level))
        if hit.size:
            return (i, first + int(hit[0]))
    return None


def htf_swing_seen(htf: pd.DataFrame, touch_time) -> bool:
    """A swing low formed before the MTF touch (the level a sweep would break), swept or not. Same bar range as
    _first_sweep_after_raw, so a sweep always implies a swing here. Only called while a funnel collects."""
    pos = int(htf.index.searchsorted(touch_time, side="left"))
    # newest first: the answer is a boolean, so the first swing found ends the scan (rev 3.2, exact)
    return any(P.swing_pattern(htf, i) is not None for i in range(min(pos, len(htf) - 1) - 1, 0, -1))


def _valid_below_floor(key: float, close: float, floor: Optional[float]) -> bool:
    """A new OCL is valid against the floor (the low of the last invalidated OCL) when its key is below the floor, or
    when it closes above the floor (owner, 2026-12-12: an OCL may form above the floor if it closes above it)."""
    return floor is None or key < floor or close > floor


def _htf_stage_raw(htf: pd.DataFrame, start_time, floor: Optional[float], before_time=None, side: str = "BUY"):
    """First HTF OCL (oldest first) forming at or after start_time whose key is touched after it forms.
    With a floor, the key must sit below it. Returns (end_index, ocl, touch_index) or None.
    Audit 2026-12-12: an OCL whose key is not touched yet no longer stops the search. A later OCL that is touched is
    returned, so a second OCL formed while the first is still waiting is seen."""
    _, hh, hl, _ = _arrays(htf)
    sell = side == "SELL"
    # The index is sorted, so "index[m] < start_time" is "m < first": one binary search, not a scan from bar 3.
    first = max(3, int(htf.index.searchsorted(start_time, side="left")))
    for m in range(first, len(htf)):
        if before_time is not None and htf.index[m] >= before_time:
            break                             # owner (2026-12-12): the OCL must form before the sweep is voided
        o = P.ocl_rrg_sell(htf, m) if sell else P.ocl_rrg(htf, m)
        if o is None:
            continue
        if floor is not None:
            close = float(htf["close"].iloc[m])
            ok = _valid_above_ceiling(o["key_level"], close, floor) if sell else \
                _valid_below_floor(o["key_level"], close, floor)
            if not ok:
                continue
        key = o["key_level"]
        hit = np.flatnonzero((hl[m + 1:] <= key) & (key <= hh[m + 1:]))   # first touch after m, vectorised
        if not hit.size:
            continue                          # formed, key not touched yet: keep looking at later OCLs
        return m, o, m + 1 + int(hit[0])
    return None


def htf_low_of(htf: pd.DataFrame, m: int, ocl: dict, side: str = "BUY") -> float:
    """The HTF structure level of an OCL: its lowest low for BUY, its highest high for SELL (the HTF high)."""
    _, hh, hl, _ = _arrays(htf)
    if side == "SELL":
        return float(max(hh[_ocl_start(m, ocl): m + 1]))
    return float(min(hl[_ocl_start(m, ocl): m + 1]))


def htf_invalid_time(htf: pd.DataFrame, after_index: int, htf_low: float, side: str = "BUY"):
    """First HTF closed bar that breaks the structure level: a close below it (BUY), or above the HTF high (SELL)."""
    hc = htf["close"].to_numpy(dtype=float)
    sell = side == "SELL"
    for p in range(after_index + 1, len(htf)):
        if _breach(hc[p], htf_low, sell):
            return htf.index[p]
    return None


def htf_cons_touch_time(htf: pd.DataFrame, hp: int, ocl: dict, inval_time):
    _, hh, hl, _ = _arrays(htf)
    level = ocl["conservative"]
    for q in range(hp + 1, len(htf)):
        t = htf.index[q]
        if inval_time is not None and t >= inval_time:
            break
        if hl[q] <= level <= hh[q]:
            return t
    return None


def mtf_cons_touch_time(kind: str, mtf: pd.DataFrame, touch_time, mtf_inval_time, end=None):
    if kind in Q.CONSERVATIVE_ONLY_KINDS:             # owner rule 2026-12-16: no aggressive phase, the touch is the conservative touch
        return touch_time
    if end is None:                                   # the newest setup, as before
        setup = Q.newest_setup(mtf, kind)
        if setup is None:
            return None
        end, _ = setup
    cons = Q.mtf_conservative(mtf, kind, end)
    if cons is None:
        return None
    _, mh, ml, _ = _arrays(mtf)
    for k in range(mtf.index.get_loc(touch_time) + 1, len(mtf)):
        t = mtf.index[k]
        if mtf_inval_time is not None and t >= mtf_inval_time:
            break
        if ml[k] <= cons <= mh[k]:
            return t
    return None


_LTF_BUF_CAP = 1024               # bars of history a kept run holds for its continuity check (frames are window_bars long)


def _ns(index: pd.DatetimeIndex) -> np.ndarray:
    """Bar times as int64 nanoseconds, the unit Timestamp.value uses. pandas 3 stores some indexes in microseconds, so
    asi8 alone is NOT comparable with Timestamp.value (audit 2026-12-18: the LTF resume check failed on every bar and
    rebuilt the run from the window, which lost patterns once the window slid past their first candle)."""
    return index.as_unit("ns").asi8


class _LtfRun:
    """One LTF OCL loop, kept between cycles and across restarts (2026-12-16: persisted under state/ltf_runs/).
    The loop's own clock is `seq`, the number of bars it has processed, not an index into the frame, so the state
    does not depend on how many bars a call receives. A candidate records `born` (its seq) and `touch_after`: the seq
    from which it may touch. A non-sell-fail candidate may touch from the bar after it formed. A sell-fail candidate
    waits for its confirm bar (the first close above its confirm level, green with a body over 50 %), and may touch
    from the bar after that. A first close that fails the confirm voids the candidate.
    A kept run is reused only if the frame holds the same bars it read, by time and by price (see _resume_pos)."""

    def __init__(self, after_time, htf_low: float, htf_inval_time, mtf_inval_time, side: str = "BUY") -> None:
        self.side = side                       # "BUY" or "SELL" (plan rev 2). For a SELL, "low" below means the high.
        self.after_time = after_time
        self.htf_low = htf_low
        self.htf_inval_time = htf_inval_time
        self.mtf_inval_time = mtf_inval_time
        self.last_t = None            # time of the last bar processed
        self.seq = 0                  # bars processed so far
        self.active: list = []        # touched OCLs, live until their own invalidation (audit 2026-12-12)
        self.pending: list = []
        self.prev_low = None
        self.status = "waiting"
        self.end_time = None
        self.done = False
        self.events: List[Tuple] = []
        self.tree: List[Tuple] = []
        # Every LTF bar this run has read, in order: the bar times (ns) and (o, h, l, c). The continuity check compares
        # them with the frame, so a different LTF frame under the same key is never reused.
        self._tbuf = np.empty(0, dtype=np.int64)
        self._buf = np.empty((0, 4))
        self._n = 0

    def keep(self, ltf: pd.DataFrame, start: int) -> None:
        """Remember the bars of ltf from position `start` to the newest (the bars advance() just read). Only the last
        _LTF_BUF_CAP are kept: the continuity check needs no more than one frame."""
        o, h, l, c = _arrays(ltf)
        k = len(ltf) - start
        if k <= 0:
            return
        ns = _ns(ltf.index)[start:]
        need = self._n + k
        if need > len(self._buf):
            grown = np.empty((max(need, 2 * len(self._buf), 64), 4))
            grown[:self._n] = self._buf[:self._n]
            self._buf = grown
            gt = np.empty(len(grown), dtype=np.int64)
            gt[:self._n] = self._tbuf[:self._n]
            self._tbuf = gt
        self._buf[self._n:need] = np.column_stack((o[start:], h[start:], l[start:], c[start:]))
        self._tbuf[self._n:need] = ns
        self._n = need
        if self._n > _LTF_BUF_CAP:
            drop = self._n - _LTF_BUF_CAP
            self._buf[:_LTF_BUF_CAP] = self._buf[drop:self._n].copy()
            self._tbuf[:_LTF_BUF_CAP] = self._tbuf[drop:self._n].copy()
            self._n = _LTF_BUF_CAP

    def matches(self, ltf: pd.DataFrame, last_pos: int) -> bool:
        """True when frame rows 0..last_pos are exactly the last last_pos + 1 bars this run read: the same times and the
        same prices. This is the fail-closed continuity check, used for kept runs and for runs loaded from disk."""
        k = last_pos + 1
        if k <= 0 or k > self._n:
            return False
        if not np.array_equal(self._tbuf[self._n - k: self._n], _ns(ltf.index)[:k]):
            return False
        o, h, l, c = _arrays(ltf)
        b = self._buf[self._n - k: self._n]
        return all(np.array_equal(b[:, j], arr[:k], equal_nan=True)
                   for j, arr in enumerate((o, h, l, c)))

    def advance(self, ltf: pd.DataFrame, start: int) -> None:
        """Processes the bars of ltf from position `start` to the newest. Bars before the key time are skipped."""
        lo, lh, ll, lc = _arrays(ltf)
        n_l = len(ltf) - 1
        for k in range(start, n_l + 1):
            t = ltf.index[k]
            if t <= self.after_time or self.done:
                continue
            if self.mtf_inval_time is not None and t >= self.mtf_inval_time:
                self.status, self.done = "mtf_invalidated", True
                break
            if self.htf_inval_time is not None and t >= self.htf_inval_time:
                self.status, self.end_time, self.done = "htf_invalidated", self.htf_inval_time, True
                break
            self.seq += 1
            self._step(ltf, k, n_l, t, lo, lh, ll, lc)
        self.last_t = ltf.index[n_l]

    def _step(self, ltf, k, n_l, t, lo, lh, ll, lc) -> None:
        """One bar. Owner rule 2026-12-12: one LTF OCL is live at a time, as for the HTF. It is live from its
        aggressive touch until its own close below its low. Then the next LTF OCL must form below that low (the
        floor, kept until the next invalidation). Its stop is the HTF invalidation, not this one."""
        seq = self.seq
        sell = self.side == "SELL"
        if k == n_l:
            F.hit("ltf_window_checked")           # the loop reached the newest bar without an invalidation
            F.unique_hit("ltf_window_checked", self.after_time)
        if self.active:
            cur = self.active[0]
            if seq > cur["born"] and _breach(lc[k], cur["low"], sell):
                self.prev_low = cur["low"]        # the floor for the next LTF OCL
                self.events.append(("invalidated", cur["id"], cur["low"], t))
                self.tree.append(("ltf_invalidated", cur["id"], t))
                self.active = []
                self.pending = []                 # OCLs formed before this invalidation are not used
                # falls through: this bar may form a new OCL below the floor
            else:
                if cur["agg_touched"] and not cur["cons_touched"] and ll[k] <= cur["cons"] <= lh[k]:
                    self.events.append(("conservative", cur["id"], cur["cons"], t))
                    self.tree.append(("ltf_cons_touch", cur["id"], t))
                    cur["cons_touched"] = True
                return
        dropped = [p for p in self.pending if seq > p["born"] and _breach(lc[k], p["low"], sell)]
        for p in dropped:                         # a pending pattern killed before touch
            F.unique_hit("ltf_pending_invalidated", p["id"])
        self.pending = [p for p in self.pending if not (seq > p["born"] and _breach(lc[k], p["low"], sell))]
        chosen = next((p for p in self.pending
                       if p["touch_after"] is not None and seq > p["touch_after"]
                       and ll[k] <= p["agg"] <= lh[k]), None)
        if chosen is not None:
            self.active = [chosen]
            chosen["agg_touched"] = True
            self.pending = []
            self.events.append(("aggressive", chosen["id"], chosen["agg"], t))
            self.tree.append(("ltf_agg_touch", chosen["id"], t))
            return
        # Sell-fail confirm (owner rule 2026-12-16), read on this bar only: the first close above the confirm level must
        # be a green candle with a body over 50 %. Then the candidate may touch from the next bar. Any other first close
        # voids it. This runs after the touch check, so the confirm bar itself cannot touch.
        survivors = []
        for p in self.pending:
            # the confirm is a close THROUGH the threshold in the trade's direction (BUY: above it; SELL: below it).
            # It is not a breach, so it is written out per side (an earlier edit reused _breach and flipped BUY).
            if p["fail"] and p["touch_after"] is None and seq > p["born"] and (
                    (lc[k] < p["thr"]) if sell else (lc[k] > p["thr"])):
                # BUY: a strong green close above the level; SELL: a strong red close below it
                if (lc[k] < lo[k] if sell else lc[k] > lo[k]) and P._body_over_half(lo, lh, ll, lc, k):
                    p["touch_after"] = seq
                else:
                    F.unique_hit("ltf_pending_invalidated", p["id"])
                    continue
            survivors.append(p)
        self.pending = survivors
        # One LTF OCL at a time, pending or live (owner rule 2026-12-12): its HTF budget is drawn when it forms, so a
        # second OCL formed behind a pending one would find no slot left to touch with.
        found = (P.ltf_patterns_sell if sell else P.ltf_patterns)(ltf, k, confirm_scan=False) if not self.pending else []
        floor = self.prev_low
        if sell:
            formed = [o for o in found if floor is None or _valid_above_ceiling(o["key_level"], float(lc[k]), floor)]
        else:
            formed = [o for o in found if floor is None or _valid_below_floor(o["key_level"], float(lc[k]), floor)]
        if k == n_l and len(formed) < len(found):
            F.hit("ltf_duplicate_or_cooldown_blocked")   # newest bar: a pattern cut by the floor
            F.unique_hit("ltf_duplicate_or_cooldown_blocked", f"{t}|{len(found) - len(formed)}")
        for o in formed:
            s_ = o["start"]
            fail = bool(o.get("confirm_pending"))
            cand = {"id": f"{ltf.index[k]}|{o['break']}", "born": seq,
                    "agg": float(o["key_level"]), "cons": float(o["conservative"]),
                    "low": float((max if sell else min)((lh if sell else ll)[s_: s_ + o["pattern_len"]])),
                    "agg_touched": False, "cons_touched": False,
                    "fail": fail, "thr": float(o["confirm"]) if fail else None,
                    "touch_after": None if fail else seq}
            self.pending.append(cand)
            self.tree.append(("ltf_ocl", cand["id"], t))

    # ---- persistence (2026-12-16) -----------------------------------------------------------------------------
    def to_dict(self) -> dict:
        def ts(x):
            return None if x is None else int(pd.Timestamp(x).value)

        def cand(p):
            return {"id": str(p["id"]), "born": int(p["born"]), "agg": float(p["agg"]), "cons": float(p["cons"]),
                    "low": float(p["low"]), "agg_touched": bool(p["agg_touched"]),
                    "cons_touched": bool(p["cons_touched"]), "fail": bool(p["fail"]),
                    "thr": None if p["thr"] is None else float(p["thr"]),
                    "touch_after": None if p["touch_after"] is None else int(p["touch_after"])}

        n = self._n
        return {
            "side": self.side, "after": ts(self.after_time), "htf_low": float(self.htf_low),
            "htf_inval": ts(self.htf_inval_time), "mtf_inval": ts(self.mtf_inval_time),
            "last_t": ts(self.last_t), "seq": int(self.seq),
            "active": [cand(p) for p in self.active], "pending": [cand(p) for p in self.pending],
            "prev_low": None if self.prev_low is None else float(self.prev_low),
            "status": self.status, "end_time": ts(self.end_time), "done": bool(self.done),
            "events": [[e[0], str(e[1]), float(e[2]), ts(e[3])] for e in self.events],
            "tree": [[e[0], str(e[1]), ts(e[2])] for e in self.tree],
            "buf_t": self._tbuf[:n].tolist(), "buf": self._buf[:n].tolist(),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "_LtfRun":
        def tsv(x):
            return None if x is None else pd.Timestamp(int(x))

        def cand(q):
            return {"id": str(q["id"]), "born": int(q["born"]), "agg": float(q["agg"]), "cons": float(q["cons"]),
                    "low": float(q["low"]), "agg_touched": bool(q["agg_touched"]),
                    "cons_touched": bool(q["cons_touched"]), "fail": bool(q["fail"]),
                    "thr": None if q["thr"] is None else float(q["thr"]),
                    "touch_after": None if q["touch_after"] is None else int(q["touch_after"])}

        run = cls(tsv(d["after"]), float(d["htf_low"]), tsv(d["htf_inval"]), tsv(d["mtf_inval"]),
                  side=str(d.get("side", "BUY")))     # runs saved before the SELL mirror are BUY
        run.last_t = tsv(d["last_t"])
        run.seq = int(d["seq"])
        run.active = [cand(q) for q in d["active"]]
        run.pending = [cand(q) for q in d["pending"]]
        run.prev_low = None if d["prev_low"] is None else float(d["prev_low"])
        run.status = str(d["status"])
        run.end_time = tsv(d["end_time"])
        run.done = bool(d["done"])
        run.events = [(e[0], e[1], float(e[2]), tsv(e[3])) for e in d["events"]]
        run.tree = [(e[0], e[1], tsv(e[2])) for e in d["tree"]]
        tbuf = np.asarray(d["buf_t"], dtype=np.int64)
        buf = np.asarray(d["buf"], dtype=float).reshape(-1, 4)
        if len(tbuf) != len(buf) or len(buf) > _LTF_BUF_CAP:
            raise ValueError("bar history does not match its length")
        if run.last_t is not None and (len(tbuf) == 0 or int(tbuf[-1]) != run.last_t.value):
            raise ValueError("the last bar read is not the last bar of the history")
        run._tbuf, run._buf, run._n = tbuf, buf, len(tbuf)
        return run


# Kept runs, most recent last. The key is the setup's own inputs (its HTF key time and low, and the two invalidation
# times), so two strategies that share an HTF OCL share one run. A symbol is not in the key: setups on different
# symbols differ in price, so their keys do not collide in practice.
_LTF_RUNS: "OrderedDict[tuple, _LtfRun]" = OrderedDict()
_LTF_SLOTS = 64
_LTF_FILE_PREFIX = "ltf_run_"    # one file per kept run, in state/ (state.write_json cannot take a sub-folder)


def clear_ltf_runs(forget_disk: bool = False) -> None:
    """Drops the kept runs from memory. With forget_disk=True the persisted runs go too, so the next call rebuilds
    from the frame (a batch run). Tests use it to compare with a from-scratch run."""
    _LTF_RUNS.clear()
    if forget_disk and st.STATE_DIR.is_dir():
        for f in st.STATE_DIR.glob(f"{_LTF_FILE_PREFIX}*.json"):
            f.unlink()
        for f in st.STATE_DIR.glob(f"{_LTF_FILE_PREFIX}*.json.bak"):
            f.unlink()


def _key_text(key) -> str:
    after, htf_low, htf_inval, mtf_inval, side = key

    def ts(x):
        return "-" if x is None else str(int(pd.Timestamp(x).value))

    return f"{ts(after)}|{float(htf_low)!r}|{ts(htf_inval)}|{ts(mtf_inval)}|{side}"


def _key_file(key) -> str:
    return f"{_LTF_FILE_PREFIX}{hashlib.sha256(_key_text(key).encode()).hexdigest()}.json"


def _resume_pos(run: _LtfRun, ltf: pd.DataFrame) -> int:
    """Position in ltf of the last bar the run read, when the frame continues the run cleanly (the same bars, by time
    and price, up to that bar). -1 otherwise: the run must then be rebuilt from the frame (fail closed)."""
    if run.last_t is None:
        return -1
    ns = _ns(ltf.index)
    v = run.last_t.value
    k_ = int(np.searchsorted(ns, v, side="left"))
    pos = k_ if (k_ < len(ns) and ns[k_] == v) else -1
    if pos < 0 or not run.matches(ltf, pos):
        return -1
    return pos


def _load_run(key, ltf: pd.DataFrame):
    """The persisted run for this key if its bars continue the frame; None otherwise (missing, unreadable, or the
    bars do not match). An unreadable file is logged and the run is rebuilt, never guessed."""
    if getattr(st, "_FAST_REPLAY", False):
        return None
    try:
        obj = st.read_json(_key_file(key), None, strict=True)
    except st.StateCorrupt as e:
        log.error("LTF run state unreadable, rebuilt from the frame: %s", e)
        return None
    if not obj or obj.get("key") != _key_text(key):
        return None
    try:
        run = _LtfRun.from_dict(obj["run"])
    except (KeyError, TypeError, ValueError) as e:
        log.error("LTF run state for %s is malformed, rebuilt from the frame: %s", _key_text(key), e)
        return None
    if _resume_pos(run, ltf) < 0:
        log.warning("LTF run state for %s does not continue the frame's bars, rebuilt from the frame", _key_text(key))
        return None
    return run


def _persist(key, run: _LtfRun) -> None:
    """Writes the run under state/ltf_runs/. Skipped in the replay (its state folder is private and never restarted)."""
    if getattr(st, "_FAST_REPLAY", False):
        return
    st.write_json(_key_file(key), {"key": _key_text(key), "run": run.to_dict()})


@contextmanager
def isolated_ltf_state():
    """Reporting only. Runs cycle computations with a private, empty LTF state and no loading of persisted runs, then
    restores the live state exactly. The planner's view (and so every trade) is unaffected by what runs inside."""
    global _LTF_RUNS, _load_run
    saved, saved_load = _LTF_RUNS, _load_run
    _LTF_RUNS = OrderedDict()
    _load_run = lambda key, ltf: None
    try:
        yield
    finally:
        _LTF_RUNS = saved
        _load_run = saved_load


def _ltf_run(ltf: pd.DataFrame, after_time, htf_low: float, htf_inval_time, mtf_inval_time,
             side: str = "BUY") -> _LtfRun:
    key = (after_time, htf_low, htf_inval_time, mtf_inval_time, side)
    run = _LTF_RUNS.get(key)
    pos = -1
    if run is not None:
        pos = _resume_pos(run, ltf)
    else:
        run = _load_run(key, ltf)          # after a restart: the persisted run, if it continues this frame
        if run is not None:
            pos = _resume_pos(run, ltf)
    if pos >= 0:
        _LTF_RUNS[key] = run
        _LTF_RUNS.move_to_end(key)
        run.advance(ltf, pos + 1)
        run.keep(ltf, pos + 1)
    else:
        run = _LtfRun(after_time, htf_low, htf_inval_time, mtf_inval_time, side=side)
        run.advance(ltf, 0)
        run.keep(ltf, 0)
        _LTF_RUNS[key] = run
        _LTF_RUNS.move_to_end(key)
        while len(_LTF_RUNS) > _LTF_SLOTS:
            _LTF_RUNS.popitem(last=False)
    _persist(key, run)
    return run


def ltf_loop(ltf: pd.DataFrame, after_time, htf_low: float, htf_inval_time, mtf_inval_time, tree: list,
             side: str = "BUY"):
    """LTF OCL loop after after_time. Returns (status, end_time, paused, events). Tree events are appended to tree.
    Kept between calls (see _LtfRun): each bar is processed once."""
    run = _ltf_run(ltf, after_time, htf_low, htf_inval_time, mtf_inval_time, side)
    tree.extend(run.tree)
    paused = run.prev_low is not None and run.status == "waiting"
    return run.status, run.end_time, paused, list(run.events)


# ---- A12 step 2: scans that read one frame only -------------------------------------------------------------
# mtf_touch, first_sweep_after and htf_stage read one closed frame (MTF or HTF) and their own arguments. An LTF
# cycle passes the same MTF and HTF bars again and again: they change only when their own timeframe closes a bar.
# Results are kept per frame content (exact arrays, never identity or timestamps alone) for the last few frames,
# so a repeat call on unchanged bars does no scan. A frame with a new bar is a new content and is scanned again.
_SNAP_SLOTS = 32
# Scan memo (audit 2026-12-16, perf): key = the exact bytes of the frame's open, high, low, close and index arrays;
# value = the scan results for that content. Equal bytes mean equal content, so a hit is exact. The old list was
# searched with array_equal on up to 32 snapshots for every call, which cost more than the scans it saved.
_SNAPS: "OrderedDict[bytes, dict]" = OrderedDict()   # least recently used first


def clear_scan_memo() -> None:
    _SNAPS.clear()
    _TOUCH_MEMO.clear()
    clear_ltf_runs()


def _results_for(df: pd.DataFrame) -> dict:
    o, h, l, c = _arrays(df)
    key = b"".join(np.ascontiguousarray(a).tobytes() for a in (o, h, l, c, df.index.asi8))
    res = _SNAPS.get(key)
    if res is not None:
        _SNAPS.move_to_end(key)
        return res
    res = {}
    _SNAPS[key] = res
    if len(_SNAPS) > _SNAP_SLOTS:
        _SNAPS.popitem(last=False)
    return res


def mtf_touch(kind: str, mtf: pd.DataFrame):
    """Memoised _mtf_touch_raw, keyed by the MTF bars and the setup kind (the newest touched setup)."""
    res = _results_for(mtf)
    key = ("touch", kind)
    if key not in res:
        res[key] = _mtf_touch_raw(kind, mtf)
    return res[key]


def mtf_touches(kind: str, mtf: pd.DataFrame) -> list:
    """Memoised _mtf_touches_raw: every touched MTF setup, newest first."""
    res = _results_for(mtf)
    key = ("touches", kind)
    if key not in res:
        res[key] = _mtf_touches_raw(kind, mtf)
    return res[key]


def first_sweep_after(htf: pd.DataFrame, touch_time, side: str = "BUY") -> Optional[tuple]:
    """Memoised _first_sweep_after_raw, keyed by the HTF bars, the side and the touch time (L2: a SELL sweep and a BUY
    sweep at the same time are different results)."""
    res = _results_for(htf)
    key = ("sweep", side, touch_time)
    if key not in res:
        res[key] = _first_sweep_after_raw(htf, touch_time, side)
    return res[key]


def htf_stage(htf: pd.DataFrame, start_time, floor: Optional[float], before_time=None, side: str = "BUY"):
    """Memoised _htf_stage_raw, keyed by the HTF bars, the side, start, floor and the limit (L2). Returns a fresh copy
    of the OCL dict."""
    res = _results_for(htf)
    key = ("stage", side, start_time, floor, before_time)
    if key not in res:
        got = _htf_stage_raw(htf, start_time, floor, before_time, side)
        res[key] = None if got is None else (got[0], dict(got[1]), got[2])
    got = res[key]
    return None if got is None else (got[0], dict(got[1]), got[2])


def _cut(events: list, inval) -> list:
    """Events strictly before a setup's invalidation (None = never invalidated)."""
    return [e for e in events if inval is None or e[-1] < inval]


def census_mtf(kind: str, mtf: pd.DataFrame) -> None:
    """Counts the MTF patterns for the report, whatever the strategy's gates decide (owner, 2026-12-18). One event per
    pattern, keyed by its formation time. For the sell-fail bottom the event starts at the touch of its key level: a
    bottom pattern that never touches is not an event. For the other kinds, the aggressive touch is a status of the
    same pattern. Only does work when the funnel is collecting."""
    if not F.active():
        return
    if kind in Q.CONSERVATIVE_ONLY_KINDS:
        for touch_time, _inval, _pl, end, _lvl in mtf_touches(kind, mtf):
            F.unique_hit("mtf_pattern_formed", mtf.index[end])
        return
    for end_f, _lvl in Q.all_setups(mtf, kind):
        F.unique_hit("mtf_pattern_formed", mtf.index[end_f])
    for touch_time, _inval, _pl, end, _lvl in mtf_touches(kind, mtf):
        F.unique_hit("mtf_aggressive_touch", mtf.index[end])


def run(kind: str, mtf: pd.DataFrame, htf: pd.DataFrame, ltf: pd.DataFrame, *, sweep_on: bool = True) -> Optional[CycleEvents]:
    side = Q.side_of(kind)                        # plan rev 2, Step 4b: the SELL cycle mirrors every BUY step
    """Every live MTF setup, its live HTF OCLs and their LTF OCLs, as cycles and timed tree events (audit 2026-12-12).
    An MTF setup is live from its touch until its invalidation. An HTF OCL is live from its key touch until its own
    invalidation. An LTF OCL that forms in two HTF cycles belongs to the older one (the other cycle drops it).
    None when nothing is live (nothing to trade).
    sweep=False (Trade setup switch, 2026-12-16) skips the HTF sweep rule: the HTF OCL search starts at the MTF touch,
    the same as the kinds that have no sweep."""
    if len(mtf) < 3 or len(htf) < 4 or len(ltf) < 4:
        return None
    setups = mtf_touches(kind, mtf)
    setup_tree: List[Tuple] = []
    per_cycle: list = []                               # (Cycle, its LTF tree events with the HTF id, MTF inval)
    for touch_time, mtf_inval, _, end, level in setups:
        # two setups can touch on the same bar: the setup's own end bar keeps their ids apart (audit 2026-12-12)
        mtf_id = f"mtf|{touch_time}|{end}"
        void_time = None                       # no sweep, nothing to void (set below for the sweep kinds)
        if kind in NO_SWEEP_KINDS or not sweep_on:
            start = touch_time
        else:
            sweep = first_sweep_after(htf, touch_time, side)
            if F.active() and htf_swing_seen(htf, touch_time):
                F.hit("htf_swing_found")
                F.unique_hit("htf_swing_found", touch_time)
            if sweep is None:
                continue
            start = htf.index[sweep[1]]
            # Owner (2026-12-12, option A): a sweep is a wick under the swing low. It is confirmed only if an OCL forms
            # before a candle CLOSES under that low. That close voids the sweep, so the first OCL must form before it.
            sweep_i, sweep_k = sweep
            if side == "SELL":
                swing_level = P._swing_pattern_sell_raw(htf, sweep_i)[1]
                closes = htf["close"].to_numpy(dtype=float)
                under = np.flatnonzero(closes[sweep_k:] > swing_level)     # a close above the swing high voids it
            else:
                swing_level = P.swing_pattern(htf, sweep_i)[1]
                closes = htf["close"].to_numpy(dtype=float)
                under = np.flatnonzero(closes[sweep_k:] < swing_level)
            void_time = htf.index[sweep_k + int(under[0])] if under.size else None
        seg: List[Tuple] = []
        cons = mtf_cons_touch_time(kind, mtf, touch_time, mtf_inval, end=end)
        if cons is not None:
            seg.append(("mtf_cons_touch", mtf_id, cons))
        # One HTF OCL is live at a time (owner rule 2026-12-12). It is live until its own invalidation; the next HTF
        # OCL must form after that and below the invalidated low (the floor).
        floor = None
        while True:
            # only the first OCL after a sweep is limited by the sweep's void time; later ones start at an invalidation
            h = htf_stage(htf, start, floor, void_time if floor is None else None, side)
            if h is None:
                break
            m, ocl, hp = h
            low = htf_low_of(htf, m, ocl, side)
            key_time = htf.index[hp]
            inval = htf_invalid_time(htf, hp, low, side)
            htf_id = f"{mtf_id}|{key_time}"
            seg.append(("htf_ocl", htf_id, mtf_id, key_time))
            cons_t = htf_cons_touch_time(htf, hp, ocl, inval)
            if cons_t is not None:
                seg.append(("htf_cons_touch", htf_id, cons_t))
            ltf_tree: list = []
            status, _, _, events = ltf_loop(ltf, key_time, low, inval, mtf_inval, ltf_tree, side)
            if inval is not None:
                seg.append(("htf_invalidated", htf_id, inval))
            cyc = Cycle(status=status, htf_low=low, htf_key_time=key_time, events=list(events),
                        mtf_id=mtf_id, htf_id=htf_id)
            ltf_evs = [(e[0], e[1], htf_id, e[2]) if e[0] == "ltf_ocl" else e for e in ltf_tree]
            per_cycle.append((cyc, ltf_evs, mtf_inval))
            if status != "htf_invalidated" or inval is None:
                break
            start, floor = inval, low
        cut = _cut(seg, mtf_inval)
        setup_tree.extend(cut)
        if F.active():                                    # tracking (reporting only): HTF OCLs cut by the MTF setup's life
            kept_ids = {e[1] for e in cut if e[0] == "htf_ocl"}
            for e in seg:
                if e[0] == "htf_ocl" and e[1] not in kept_ids:
                    F.unique_hit("life_htf_cut_after_mtf_invalidation", f"{str(e[2]).split('|')[1]}|{e[3]}")
        # HTF events count only when they are inside their MTF setup's life (the events that reach the budget).
        for e in cut:
            if e[0] == "htf_ocl":
                F.unique_hit("htf_ocl_formed", f"{str(e[2]).split('|')[1]}|{e[3]}")
    if not per_cycle:
        return None
    per_cycle.sort(key=lambda x: (x[0].htf_key_time, x[0].mtf_id))
    claimed: set = set()
    cycles: List[Cycle] = []
    ltf_all: List[Tuple] = []
    for cyc, ltf_evs, mtf_inval in per_cycle:
        own = {e[1] for e in ltf_evs if e[0] == "ltf_ocl"}
        dup = own & claimed
        if dup:
            ltf_evs = [e for e in ltf_evs if e[1] not in dup]
            cyc.events = [e for e in cyc.events if e[1] not in dup]
        claimed |= own - dup
        cycles.append(cyc)
        ltf_all.extend(_cut(ltf_evs, mtf_inval))
    timed = setup_tree + ltf_all
    timed.sort(key=lambda e: (e[-1], 0 if e[0] in HIGHER_LEVEL_EVENTS else 1))
    return CycleEvents(cycles=cycles, tree_events=timed)
