"""Owner timeframe hierarchy, enforced at load time (owner decision, 2026-12-19): every multi-timeframe entry must satisfy
mtf > htf > ltf, compared by length in seconds. An invalid triple fails closed before any bar is read or any order is built.
Pure: no broker, no files.
"""
from __future__ import annotations

from typing import Iterable

from algolab.framework.timeframe import normalize_tf, TimeFrame


class TimeframeHierarchyError(ValueError):
    """A strategy entry whose timeframes break mtf > htf > ltf."""


def check_triple(htf, mtf, ltf, where: str = "") -> None:
    """Raise TimeframeHierarchyError unless seconds(mtf) > seconds(htf) > seconds(ltf)."""
    h, m, l = normalize_tf(htf), normalize_tf(mtf), normalize_tf(ltf)
    sh, sm, sl = TimeFrame(h).seconds, TimeFrame(m).seconds, TimeFrame(l).seconds
    if not (sm > sh > sl):
        prefix = f"{where}: " if where else ""
        raise TimeframeHierarchyError(
            f"{prefix}timeframe hierarchy must be mtf > htf > ltf, got mtf={m} htf={h} ltf={l}")


def check_config(cfg: dict) -> None:
    """Check every strategy entry that names an htf/mtf/ltf triple. Entries without a triple are not checked here."""
    for i, entry in enumerate(cfg.get("strategies") or []):
        p = entry.get("params") or {}
        if all(k in p for k in ("htf", "mtf", "ltf")):
            check_triple(p["htf"], p["mtf"], p["ltf"],
                         where=f"strategies[{i}] {entry.get('type', '?')}")


def check_all(cfgs: Iterable[dict]) -> None:
    for cfg in cfgs:
        check_config(cfg)
