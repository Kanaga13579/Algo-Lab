"""Profitability by the level that produced each trade (plan rev 3).

Each order carries where it came from (see seq/ladder_feed.attribution): its MTF level (e.g. "aggressive_1"),
its HTF OCL (e.g. "conservative_2"), and its LTF touch kind ("aggressive" or "conservative"). This module groups
closed trades by those labels and reports, per group: trades, win %, net P&L, profit factor, average R, and the
closing reasons. A stop-out is a close with reason SL (the framework's HTF stop) or DISASTER (the broker stop).

Pure: no broker, no files. Live, replay and seq_select all feed it the same row shape:
    {"attr": dict | None, "pnl": float | None, "r": float | None, "reason": str}
"""
from __future__ import annotations

from collections import Counter
from typing import Iterable

STOP_REASONS = ("SL", "DISASTER")
DIMENSIONS = ("mtf", "htf", "ltf")


def _group_stats(rows: list[dict]) -> dict:
    pnls = [float(r["pnl"]) for r in rows if r.get("pnl") is not None]
    wins = sum(1 for x in pnls if x > 0)
    gains = sum(x for x in pnls if x > 0)
    losses = -sum(x for x in pnls if x <= 0)
    rs = [float(r["r"]) for r in rows if r.get("r") is not None]
    reasons = Counter(str(r.get("reason") or "unknown") for r in rows)
    pf_inf = losses <= 0 and gains > 0
    if losses > 0:
        pf = round(gains / losses, 3)
    else:
        pf = None                          # no losses: undefined (inf is not valid JSON, so it is a flag)
    return {"trades": len(rows), "wins": wins,
            "win_pct": round(100.0 * wins / len(pnls), 1) if pnls else None,
            "net": round(sum(pnls), 2), "pf": pf, "pf_inf": pf_inf,
            "avg_r": round(sum(rs) / len(rs), 3) if rs else None,
            "stopouts": sum(reasons.get(k, 0) for k in STOP_REASONS),
            "reasons": dict(sorted(reasons.items()))}


def _key(attr: dict | None, dim: str) -> str | None:
    if not attr:
        return None
    if dim == "combo":
        return f"{attr.get('mtf')} | {attr.get('htf')} | {attr.get('ltf')}"
    return attr.get(dim)


def summarize(rows: Iterable[dict], min_trades: int = 3, top: int = 5) -> dict:
    """Groups rows by MTF level, HTF OCL, LTF touch kind and the full combination. `best` lists the most profitable
    combinations (by net P&L) that have at least min_trades trades. Rows with no attribution (plain strategies) are
    counted, not grouped."""
    rows = list(rows)
    attributed = [r for r in rows if r.get("attr")]
    out: dict = {"trades": len(rows), "attributed": len(attributed),
                 "unattributed": len(rows) - len(attributed), "min_trades": int(min_trades)}
    for dim in (*DIMENSIONS, "combo"):
        groups: dict[str, list[dict]] = {}
        for r in attributed:
            k = _key(r["attr"], dim)
            if k is not None:
                groups.setdefault(k, []).append(r)
        table = {k: _group_stats(v) for k, v in sorted(groups.items())}
        out[f"by_{dim}"] = table
    combos = [(k, s) for k, s in out["by_combo"].items() if s["trades"] >= int(min_trades)]
    combos.sort(key=lambda kv: (kv[1]["net"], kv[1]["trades"]), reverse=True)
    out["best"] = [{"combo": k, **s} for k, s in combos[:top]]
    # Stop-outs by the level that produced the trade: how many closed at the HTF stop (SL) or the broker stop (DISASTER).
    out["stopouts"] = {dim: stop_table(out[f"by_{dim}"]) for dim in DIMENSIONS}
    for dim in DIMENSIONS:
        ranked = [(k, s) for k, s in out[f"by_{dim}"].items() if s["trades"] >= int(min_trades)]
        ranked.sort(key=lambda kv: (kv[1]["net"], kv[1]["trades"]), reverse=True)
        out[f"best_{dim}"] = [{"label": k, **s} for k, s in ranked[:top]]
    return out


def stop_table(groups: dict) -> list[dict]:
    """One row per label: stop-outs of that level, split SL and DISASTER, against its trades."""
    rows = []
    for label, st in groups.items():
        reasons = st.get("reasons", {})
        sl = int(reasons.get("SL", 0))
        disaster = int(reasons.get("DISASTER", 0))
        rows.append({"label": label, "trades": st["trades"], "SL": sl, "DISASTER": disaster,
                     "stopouts": sl + disaster,
                     "stop_pct": round(100.0 * (sl + disaster) / st["trades"], 1) if st["trades"] else None})
    rows.sort(key=lambda r: (-r["stopouts"], r["label"]))
    return rows


def rows_from_journal(journal_rows: Iterable[dict]) -> list[dict]:
    """Closed trades from the journal: each close row joined to its open row by ticket (live and replay)."""
    rows = list(journal_rows)
    opens = {r.get("ticket"): r.get("attr") for r in rows if r.get("kind") == "open"}
    out = []
    for r in rows:
        if r.get("kind") != "close":
            continue
        out.append({"attr": opens.get(r.get("ticket")), "pnl": r.get("pnl"), "r": r.get("r"),
                    "reason": r.get("reason")})
    return out


def _pf_text(s: dict) -> str:
    return "inf" if s.get("pf_inf") else str(s.get("pf"))


def format_lines(report: dict, top_n: int = 5) -> list[str]:
    """Plain text for the console: best combinations first, then each level."""
    lines = [f"trades {report['trades']}  attributed {report['attributed']}  "
             f"unattributed {report['unattributed']}  min trades per group {report['min_trades']}"]
    if report["best"]:
        lines.append("best combinations (MTF | HTF OCL | LTF touch), by net:")
        for b in report["best"][:top_n]:
            lines.append(f"  {b['combo']:44s} n {b['trades']:4d}  win {b['win_pct']}%  net {b['net']}  "
                         f"PF {_pf_text(b)}  avgR {b['avg_r']}  stopouts {b['stopouts']}")
    else:
        lines.append(f"no combination reached {report['min_trades']} trades yet")
    for dim, title in (("mtf", "MTF level"), ("htf", "HTF OCL"), ("ltf", "LTF touch")):
        table = report[f"by_{dim}"]
        if not table:
            continue
        lines.append(f"{title}:")
        for k, s in table.items():
            lines.append(f"  {k:24s} n {s['trades']:4d}  win {s['win_pct']}%  net {s['net']}  PF {_pf_text(s)}  "
                         f"avgR {s['avg_r']}  stopouts {s['stopouts']}")
    for dim, title in (("mtf", "MTF level"), ("htf", "HTF OCL"), ("ltf", "LTF touch")):
        rows = report.get("stopouts", {}).get(dim) or []
        if not rows:
            continue
        lines.append(f"stop-outs by {title} (SL = HTF stop, DISASTER = broker stop):")
        for r in rows:
            lines.append(f"  {title} {r['label']:22s} stop-outs {r['stopouts']:3d} of {r['trades']:3d} trades  "
                         f"(SL {r['SL']}, DISASTER {r['DISASTER']}, {r['stop_pct']}%)")
    return lines
