"""Gate-funnel counters for the seq_* evaluation path.

Counts how many closed bars pass each gate, in the order the code evaluates them, and why candidates are blocked.
Counting is a side effect only: it never changes a decision.

Off by default: hit() and block() do nothing unless a replay wraps its run in collect(). The live path never does,
so it pays one None check per gate. Each process has its own active collector, so a process pool gives each
replay its own counts.

Scopes (plan rev 2, Phase 5): inside scope(name), every count is added to the overall totals AND to a per-scope
child (the Bot uses "strategy|entry|symbol" as the scope). Overall totals are unchanged by scopes, so callers that
read them (seq_select, validation) get the same numbers as before.
"""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from typing import Iterator, Optional

# Gates in the order the code evaluates them for one closed bar (MTF setup and HM run before the HTF sweep check).
GATES = ("bars_evaluated", "mtf_setup_ok", "mtf_hm_ok", "htf_sweep_ok", "ltf_trigger_ok", "risk_rr_ok",
         "orders_emitted")

# Sub-stage counters: each counts the bars (or closed group exits) where that condition held. They are not a
# chain, so they are reported on their own and never feed the "dropped" arithmetic of GATES.
#   MTF / HTF: the conservative MTF touch, and the conservative touch that also has the HTF sweep.
#   LTF: the pattern formed on the newest bar, the aggressive trigger, any level touch on the newest bar.
#   Exits: how each group closed (aggressive target, conservative trail in profit, HTF stop-out).
SUBSTAGES = ("htf_swing_found", "mtf_conservative_touch", "mtf_conservative_touch_htf_ocl", "ltf_window_checked",
             "ltf_pattern_found", "ltf_duplicate_or_cooldown_blocked", "ltf_aggressive_trigger", "ltf_level_touched",
             "ltf_pending_invalidated",
             "htf_aggressive_ocl_1", "htf_aggressive_ocl_2", "htf_aggressive_ocl_3",
             "htf_conservative_ocl_1", "htf_conservative_ocl_2",
             "aggressive_target_hit", "conservative_trailed_target_hit", "stopout_htf_ocl")

_ACTIVE: Optional["Funnel"] = None


class Funnel:
    def __init__(self) -> None:
        self.gates: Counter = Counter()
        self.blocks: Counter = Counter()
        self.unique: dict = {}            # gate -> set of distinct event keys (audit 2026-12-12: per-bar vs per-event)
        self.scopes: dict = {}            # scope name -> child Funnel (children never have children)
        self.scope: Optional[str] = None  # the scope currently open, or None

    def _child(self) -> "Funnel":
        return self.scopes.setdefault(self.scope, Funnel())

    def _events(self, name: str) -> int:
        """Events for a gate: distinct event keys where the gate records them (audit 2026-12-12: count per event),
        else the per-bar count (for gates that are already one event, such as bars_evaluated)."""
        if name in self.unique:
            return len(self.unique[name])
        return int(self.gates.get(name, 0))

    def _plain(self) -> dict:
        # Level counters (mtf_*, htf_*, ltf_*, plan rev 3) are reported next to the fixed sub-stages.
        extra = sorted(k for k in (set(self.unique) | set(self.gates))
                       if k not in GATES and k not in SUBSTAGES and k.startswith(("mtf_", "htf_", "ltf_", "life_")))
        return {"gates": {g: self._events(g) for g in GATES},
                "substages": {s: self._events(s) for s in (*SUBSTAGES, *extra)},
                "per_bar": {n: int(self.gates.get(n, 0)) for n in (*GATES, *SUBSTAGES, *extra)},
                "blocks": dict(sorted(self.blocks.items()))}

    def as_dict(self) -> dict:
        """Plain ints, so the result can be saved as JSON. `gates` and `substages` count EVENTS (each event once).
        `per_bar` keeps the old per-bar counts, which repeat one setup on every bar it stays true. Every name is
        present, zero when never reached. `by_scope` (only when scopes were used) has the same shape per scope."""
        out = self._plain()
        if self.scopes:
            out["by_scope"] = {name: child._plain() for name, child in sorted(self.scopes.items())}
        return out


def active() -> bool:
    """True inside collect(). Lets a caller skip building a count's inputs when nothing is collecting."""
    return _ACTIVE is not None


def hit(gate: str, n: int = 1) -> None:
    if _ACTIVE is not None:
        _ACTIVE.gates[gate] += n
        if _ACTIVE.scope is not None:
            _ACTIVE._child().gates[gate] += n


def unique_hit(gate: str, key) -> None:
    """Counts one DISTINCT event per gate. A gate counted per bar (hit) repeats the same event on every bar it
    stays true; this counts it once, under its own key (for example the MTF touch time or the LTF OCL id)."""
    if _ACTIVE is not None:
        _ACTIVE.unique.setdefault(gate, set()).add(str(key))
        if _ACTIVE.scope is not None:
            _ACTIVE._child().unique.setdefault(gate, set()).add(str(key))


def first_time(gate: str, key) -> bool:
    """True the first time this key is seen for this gate in the active collector, False after that (reporting only)."""
    if _ACTIVE is None:
        return False
    seen = _ACTIVE.unique.setdefault(gate, set())
    k = str(key)
    if k in seen:
        return False
    seen.add(k)
    return True


def block(reason: str) -> None:
    if _ACTIVE is not None:
        _ACTIVE.blocks[reason] += 1
        if _ACTIVE.scope is not None:
            _ACTIVE._child().blocks[reason] += 1


@contextmanager
def collect() -> Iterator[Funnel]:
    """Count every gate and block inside the block. Nesting restores the outer collector on exit."""
    global _ACTIVE
    prev, _ACTIVE = _ACTIVE, Funnel()
    try:
        yield _ACTIVE
    finally:
        _ACTIVE = prev


@contextmanager
def scope(name: str) -> Iterator[None]:
    """Attribute every count inside the block to `name` as well as to the overall totals. No-op with no collector."""
    if _ACTIVE is None:
        yield
        return
    prev = _ACTIVE.scope
    _ACTIVE.scope = str(name)
    try:
        yield
    finally:
        _ACTIVE.scope = prev
