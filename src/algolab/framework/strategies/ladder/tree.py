"""Three-level risk budget tree (plan 6.5). Pure: no broker, no clock, no files.

Ported from Algo-Pro src/quant/engines/alpha/strategies/risk_tree.py at commit 32442ef (owner 2026-11-20).
Differences from the source: this module header, symbol_allocation_pct(), and the budget pool gate
(SlotGate and plan(), owner decisions of 2026-12-11). The budget functions (stage_slot, tree_budgets) are unchanged.

Each level has a budget pool. MTF is the pool over its HTF OCLs (parent = the symbol allocation). Each HTF OCL is
a pool over its LTF OCLs (parent = the budget that HTF OCL drew). aggressive_share (personal config, default 0.60)
sets the split. The flow, per level:
  a. Aggressive phase: the first 3 OCLs at the level each take an aggressive slot = parent x share / 3.
  b. Touch: a conservative touch at the level ends the aggressive phase. It is accepted after the level's first
     OCL, even before 3 aggressive OCLs have formed. Before any OCL, a touch is refused.
     With no touch, the level waits after 3 aggressive OCLs (no timer).
  c. After a touch, the conservative pool = parent - aggressive drawn. That equals parent x (1 - share) plus the
     unused aggressive budget.
  d. Each OCL after the touch draws parent x (1 - share) / 2 from the pool, capped at what is left. The last draw
     takes the remainder. Draws stop when the pool is empty.
  e. Forfeit: an HTF OCL's unused budget is forfeited at HTF invalidation. The MTF level's unused budget is forfeited
     at the end of the MTF cycle. Nothing passes to the next level.
  f. A second conservative touch at the same level does nothing.
  g. The planner is stateless: the same events always give the same decisions.

At 2.5 % allocation and share 0.60: HTF OCL 0.50 %, LTF OCL 0.10 % (aggressive draw 0.10 %, conservative draws 0.10 %).
Each LTF OCL splits 60/40 between its leaves: aggressive touch 0.06 %, conservative touch 0.04 % (at 2.5 %).

tree_budgets() gives nominal slot sizes. Its `entry` table is not used by the planner: a leaf is the LTF OCL draw x share
(aggressive touch) or x (1 - share) (conservative touch).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple

AGGRESSIVE_COUNT = 3        # MTF level: 3 aggressive OCLs, then 2 conservative (owner rule 2026-12-12)
CONSERVATIVE_COUNT = 2
HTF_AGGRESSIVE_COUNT = 3    # HTF level: 3 aggressive LTF OCLs, then 2 conservative LTF OCLs (owner, 2026-12-12)
HTF_CONSERVATIVE_COUNT = 2
SHARE_MIN = 0.30           # known difference: config/risk.json bounds are 50 to 80 (see docs/IMPLEMENTATION_PHASES_LADDER_POOL.md)
SHARE_MAX = 0.80
DEFAULT_AGGRESSIVE_SHARE = 0.60
REFERENCE_SYMBOL_PCT = 0.04  # 4 % = the reference the fractions were derived from
EPS = 1e-12                  # pool below this is empty


def validate_share(aggressive_share: float) -> float:
    """Owner-confirmed range. Anything outside it is refused, never clamped."""
    s = float(aggressive_share)
    if not (SHARE_MIN <= s <= SHARE_MAX):
        raise ValueError(f"aggressive_share must be between {SHARE_MIN} and {SHARE_MAX}, got {s}")
    return s


AGGRESSIVE = "aggressive"
CONSERVATIVE = "conservative"


def stage_slot(parent_budget: float, stage: str, aggressive_share: float) -> float:
    """One nominal slot of a level, given its parent's budget (fraction of equity).

    aggressive slot   = parent x share / 3
    conservative slot = parent x (1 - share) / 2
    """
    share = validate_share(aggressive_share)
    if stage == AGGRESSIVE:
        return float(parent_budget) * share / AGGRESSIVE_COUNT
    if stage == CONSERVATIVE:
        return float(parent_budget) * (1.0 - share) / CONSERVATIVE_COUNT
    raise ValueError(f"unknown stage {stage!r}")


@dataclass(frozen=True)
class TreeBudgets:
    """Every nominal budget in the tree, as fractions of equity. Keys are the parent stage, then the child stage."""
    allocation: float                       # symbol allocation (fraction of equity, 0.04 = 4 %)
    aggressive_share: float
    htf_slot: Dict[str, float]              # HTF OCL budget by its MTF stage
    ltf_slot: Dict[tuple, float]            # LTF OCL budget by (HTF stage, LTF stage)
    entry: Dict[tuple, float]               # unused by the planner (see module docstring)

    def as_percent(self) -> Dict[str, object]:
        return {
            "allocation_pct": self.allocation * 100,
            "htf_slot_pct": {k: v * 100 for k, v in self.htf_slot.items()},
            "ltf_slot_pct": {"/".join(k): v * 100 for k, v in self.ltf_slot.items()},
            "entry_pct": {"/".join(k): v * 100 for k, v in self.entry.items()},
        }


def tree_budgets(allocation_pct: float, aggressive_share: float = DEFAULT_AGGRESSIVE_SHARE) -> TreeBudgets:
    """The nominal tree for one symbol allocation (percent, e.g. 4.0 or 1.0)."""
    if allocation_pct is None or float(allocation_pct) <= 0:
        raise ValueError("symbol allocation must be a positive percent")
    share = validate_share(aggressive_share)
    alloc = float(allocation_pct) / 100.0
    htf = {st: stage_slot(alloc, st, share) for st in (AGGRESSIVE, CONSERVATIVE)}
    ltf = {(h, l): stage_slot(htf[h], l, share)
           for h in (AGGRESSIVE, CONSERVATIVE) for l in (AGGRESSIVE, CONSERVATIVE)}
    entry = {(h, l, e): stage_slot(ltf[(h, l)], e, share)
             for h in (AGGRESSIVE, CONSERVATIVE) for l in (AGGRESSIVE, CONSERVATIVE)
             for e in (AGGRESSIVE, CONSERVATIVE)}
    return TreeBudgets(allocation=alloc, aggressive_share=share, htf_slot=htf, ltf_slot=ltf, entry=entry)


@dataclass
class SlotGate:
    """Budget of one level: an aggressive part split into `aggressive_count` OCL slots, and a conservative part split
    into `conservative_count` slots. Audit 2026-12-12 (owner rule):
      - MTF level: 3 aggressive OCLs, then 2 conservative OCLs.
      - HTF level (its LTF OCLs): 3 aggressive LTF OCLs, then 2 conservative LTF OCLs.
    An aggressive slot that is not filled by the time of the conservative touch is moved to the first conservative
    OCL. Every conservative OCL has the same conservative slot; only the first one also carries that unused
    aggressive budget. Nothing is created: the parts add up to the parent exactly.

    `parent` is the budget of the level's parent OCL (fraction of equity)."""
    parent: float = 0.0
    aggressive_share: float = DEFAULT_AGGRESSIVE_SHARE
    aggressive_count: int = AGGRESSIVE_COUNT
    conservative_count: int = CONSERVATIVE_COUNT
    aggressive_used: int = 0
    conservative_used: int = 0
    touched: bool = False
    aggressive_drawn: float = 0.0
    conservative_drawn: float = 0.0
    carry: float = 0.0                          # unused aggressive budget, moved to the first conservative OCL
    last_refusal: Optional[str] = None          # why the last on_new_ocl was refused

    def __post_init__(self) -> None:
        self.aggressive_share = validate_share(self.aggressive_share)

    @property
    def aggressive_slot(self) -> float:
        return float(self.parent) * self.aggressive_share / self.aggressive_count

    @property
    def conservative_slot(self) -> float:
        return float(self.parent) * (1.0 - self.aggressive_share) / self.conservative_count

    @property
    def pool_left(self) -> float:
        """Budget not yet drawn at this level (aggressive slots not formed are still in it until the touch)."""
        return max(0.0, float(self.parent) - self.aggressive_drawn - self.conservative_drawn)

    @property
    def waiting(self) -> bool:
        """No touch yet, and every aggressive OCL is used: the level waits for a conservative touch."""
        return not self.touched and self.aggressive_used >= self.aggressive_count

    def on_conservative_touch(self) -> bool:
        """Ends the aggressive phase. Accepted once per level, whether or not any aggressive OCL formed (owner, 2026-12-12:
        if none formed, the whole aggressive budget pools into the conservative side). The unused aggressive slots
        move to the carry for the first conservative OCL. Returns True when accepted."""
        if self.touched:
            return False
        self.touched = True
        self.carry = max(0, self.aggressive_count - self.aggressive_used) * self.aggressive_slot
        return True

    def on_new_ocl(self) -> Tuple[Optional[str], float]:
        """A new OCL forms. Returns (stage it takes, budget it draws), or (None, 0.0) when refused."""
        self.last_refusal = None
        if not self.touched:
            if self.aggressive_used < self.aggressive_count:
                self.aggressive_used += 1
                draw = self.aggressive_slot
                self.aggressive_drawn += draw
                return AGGRESSIVE, draw
            self.last_refusal = "aggressive_slots_full_waiting"
            return None, 0.0                          # waiting for a conservative touch
        if self.conservative_used >= self.conservative_count:
            self.last_refusal = "conservative_slots_full"
            return None, 0.0
        draw = self.conservative_slot + (self.carry if self.conservative_used == 0 else 0.0)
        self.conservative_used += 1
        self.conservative_drawn += draw
        return CONSERVATIVE, draw

    def to_doc(self) -> Dict[str, object]:
        return {"parent": self.parent, "aggressive_share": self.aggressive_share,
                "aggressive_count": self.aggressive_count, "conservative_count": self.conservative_count,
                "aggressive_used": self.aggressive_used, "conservative_used": self.conservative_used,
                "touched": self.touched, "aggressive_drawn": self.aggressive_drawn,
                "conservative_drawn": self.conservative_drawn, "carry": self.carry}

    @staticmethod
    def from_doc(d: Dict[str, object]) -> "SlotGate":
        return SlotGate(
            parent=float(d.get("parent", 0.0)),
            aggressive_share=float(d.get("aggressive_share", DEFAULT_AGGRESSIVE_SHARE)),
            aggressive_count=int(d.get("aggressive_count", AGGRESSIVE_COUNT)),
            conservative_count=int(d.get("conservative_count", CONSERVATIVE_COUNT)),
            aggressive_used=int(d["aggressive_used"]),
            conservative_used=int(d["conservative_used"]),
            touched=bool(d.get("touched", d.get("armed", False))),
            aggressive_drawn=float(d.get("aggressive_drawn", 0.0)),
            conservative_drawn=float(d.get("conservative_drawn", 0.0)),
            carry=float(d.get("carry", 0.0)),
        )


# ---- planner -------------------------------------------------------------------------------------
# Events, in time order (produced by the replay / bot):
#   ("mtf_cons_touch",)            MTF conservative key level touched
#   ("htf_ocl", ocl_id)            a new HTF OCL formed (its key touched) inside the MTF cycle
#   ("htf_cons_touch",)            the current HTF OCL's conservative key level touched
#   ("ltf_ocl", ocl_id)            a new LTF OCL formed inside the current HTF OCL
#   ("ltf_agg_touch", ocl_id)      the LTF OCL's aggressive level touched
#   ("ltf_cons_touch", ocl_id)     the same LTF OCL's conservative level touched
#   ("ltf_invalidated", ocl_id)    the LTF OCL closed (its untouched budget is forfeited)
#   ("htf_invalidated",)           the current HTF OCL closed (its LTF pool ends; unused budget is forfeited)
@dataclass(frozen=True)
class Decision:
    event: tuple
    level: str                 # mtf | htf | ltf
    stage: Optional[str]       # aggressive | conservative | leaf_aggressive | leaf_conservative | None
    fraction: float            # budget as a fraction of equity (0 when refused)
    refused: Optional[str]     # None, or why nothing was allocated
    slot: Optional[int] = None  # slot number at its level: aggressive 1-3; conservative 1..n in draw order (None when refused)
    # LTF touches only: ((mtf stage, mtf slot, mtf budget) or None, (htf stage, htf slot, htf budget) or None,
    # leaf stage) of the OCL's chain. Budgets are fractions of equity, as in `fraction`.
    context: tuple = ()


def _slot_no(gate: "SlotGate", stage: str) -> int:
    """Slot number a stage just took from its gate (call right after on_new_ocl)."""
    return gate.aggressive_used if stage == AGGRESSIVE else gate.conservative_used


def plan(events, allocation_pct: float, aggressive_share: float = DEFAULT_AGGRESSIVE_SHARE) -> list:
    """Budget for every event. Stateless: the same events always give the same decisions.

    Audit 2026-12-12: several MTF setups and several HTF OCLs can be live at once. Each MTF setup has its own budget
    gate, and each HTF OCL has its own gate (its pool, drawn from its MTF setup's gate). An event carries its id:
      ("mtf_cons_touch", mtf_id, t)            ("htf_ocl", htf_id, mtf_id, t)     ("htf_cons_touch", htf_id, t)
      ("htf_invalidated", htf_id, t)            ("ltf_ocl", ltf_id, htf_id, t)
    The ltf_* events of an LTF OCL still follow the LTF id. Events without ids (the older shape: one MTF, one HTF
    live) attach to the single current MTF setup and the latest HTF OCL, as before.
    An LTF OCL's budget is fixed when it forms (its draw from its HTF pool). Its aggressive touch uses share of it and
    its conservative touch uses (1 - share) of it. Each touch is used at most once, and only while its OCL is open."""
    events = list(events)
    t = tree_budgets(allocation_pct, aggressive_share)
    share = t.aggressive_share
    # The allocation is shared by the MTF setups in this evaluation, so the total granted never exceeds it
    # (the invariant tested in test_seq_cycle.py). Each setup gets an equal part: stateless, so the same events
    # always give the same split.
    mtf_keys = set()
    for ev in events:
        if ev[0] == "mtf_cons_touch" and len(ev) == 3:
            mtf_keys.add(ev[1])
        elif ev[0] == "htf_ocl" and len(ev) == 4:
            mtf_keys.add(ev[2])
    setup_parent = t.allocation / max(1, len(mtf_keys))
    mtf_gates: dict = {}       # MTF setup id (None for the legacy single MTF) -> SlotGate
    htf_gates: dict = {}       # HTF OCL id -> [SlotGate of its LTF pool, (stage, slot, budget) drawn from its MTF]
    cur_htf = None             # id of the latest HTF OCL (what an event without an id refers to)
    ltf = {}                   # open LTF OCLs: id -> {"budget", "stage", "agg", "cons", "open", "ctx"}
    out = []

    def mtf_gate(key) -> SlotGate:
        if key not in mtf_gates:
            parent = t.allocation if key is None else setup_parent
            mtf_gates[key] = SlotGate(parent=parent, aggressive_share=share)
        return mtf_gates[key]

    for ev in events:
        kind = ev[0]
        if kind == "mtf_cons_touch":
            key = ev[1] if len(ev) == 3 else None
            accepted = mtf_gate(key).on_conservative_touch()
            out.append(Decision(ev, "mtf", None, 0.0, None if accepted else "not_waiting"))
        elif kind == "htf_ocl":
            hid = ev[1]
            parent = ev[2] if len(ev) == 4 else None
            gate = mtf_gate(parent)
            stage, budget = gate.on_new_ocl()
            if stage is None:
                htf_gates.pop(hid, None)
                if cur_htf == hid:
                    cur_htf = None
                out.append(Decision(ev, "mtf", None, 0.0, "mtf_slots_used_or_not_armed"))
                continue
            mtf_ctx = (stage, _slot_no(gate, stage), budget)
            htf_gates[hid] = [SlotGate(parent=budget, aggressive_share=share, aggressive_count=HTF_AGGRESSIVE_COUNT,
                                       conservative_count=HTF_CONSERVATIVE_COUNT), mtf_ctx]
            cur_htf = hid
            out.append(Decision(ev, "mtf", stage, budget, None, slot=mtf_ctx[1]))
        elif kind == "htf_cons_touch":
            key = ev[1] if len(ev) == 3 else cur_htf
            entry = htf_gates.get(key) if key is not None else None
            if entry is None:
                out.append(Decision(ev, "htf", None, 0.0, "no_open_htf_ocl"))
            else:
                accepted = entry[0].on_conservative_touch()
                out.append(Decision(ev, "htf", None, 0.0, None if accepted else "not_waiting"))
        elif kind == "ltf_ocl":
            # Option B (owner, 2026-12-12): forming draws nothing. The LTF OCL takes its HTF slot only when it goes
            # live (its aggressive touch), so a pattern killed before its touch uses no slot.
            parent = ev[2] if len(ev) == 4 else cur_htf
            if parent is None or parent not in htf_gates:
                out.append(Decision(ev, "ltf", None, 0.0, "no_open_htf_ocl"))
                continue
            ltf[ev[1]] = {"parent": parent, "budget": 0.0, "agg": False, "cons": False, "open": True, "ctx": None}
            out.append(Decision(ev, "ltf", None, 0.0, None))
        elif kind == "ltf_agg_touch":
            o = ltf.get(ev[1])
            if o is None or not o["open"]:
                out.append(Decision(ev, "ltf", None, 0.0, "no_open_ltf_ocl"))
            elif o["agg"]:
                out.append(Decision(ev, "ltf", None, 0.0, "already_used"))
            else:
                entry = htf_gates.get(o["parent"])
                if entry is None:
                    out.append(Decision(ev, "ltf", None, 0.0, "no_open_htf_ocl"))
                    continue
                stage, budget = entry[0].on_new_ocl()          # the HTF slot is drawn now, at going live
                if stage is None:
                    out.append(Decision(ev, "ltf", None, 0.0, "htf_slots_used_or_not_armed"))
                    continue
                htf_ctx = (stage, _slot_no(entry[0], stage), budget)
                o.update(agg=True, budget=budget, ctx=(entry[1], htf_ctx))
                out.append(Decision(ev, "ltf", "leaf_aggressive", budget * share, None,
                                    context=(entry[1], htf_ctx, "leaf_aggressive"), slot=htf_ctx[1]))
        elif kind == "ltf_cons_touch":
            o = ltf.get(ev[1])
            if o is None or not o["open"]:
                out.append(Decision(ev, "ltf", None, 0.0, "no_open_ltf_ocl"))
            elif not o["agg"]:
                out.append(Decision(ev, "ltf", None, 0.0, "not_live"))   # a conservative entry needs the live OCL
            elif o["cons"]:
                out.append(Decision(ev, "ltf", None, 0.0, "already_used"))
            else:
                o["cons"] = True
                out.append(Decision(ev, "ltf", "leaf_conservative", o["budget"] * (1.0 - share), None,
                                    context=(o["ctx"][0], o["ctx"][1], "leaf_conservative")))
        elif kind == "ltf_invalidated":
            o = ltf.get(ev[1])
            if o is not None:
                o["open"] = False
            out.append(Decision(ev, "ltf", None, 0.0, None))
        elif kind == "htf_invalidated":
            key = ev[1] if len(ev) == 3 else cur_htf          # its unused pool is forfeited; nothing carries over
            htf_gates.pop(key, None)
            if cur_htf == key:
                cur_htf = None
            out.append(Decision(ev, "htf", None, 0.0, None))
        else:
            raise ValueError(f"unknown event {kind!r}")
    return out


def symbol_allocation_pct(n_symbols: int) -> float:
    """Plan 6.5: each symbol gets min(2.5 %, 8 % / n) of equity. Returned as a percent."""
    if n_symbols is None or int(n_symbols) < 1:
        raise ValueError("n_symbols must be at least 1")
    return min(2.5, 8.0 / int(n_symbols))
