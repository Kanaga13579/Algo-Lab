"""Trade journal: one append-only JSON-lines file in the state folder. Every executed order writes an
"open" line. Every framework closure writes a "close" line with the P&L and where it came from:

  pnl_source = "broker"   realised profit from the broker's deal history (commission and swap included)
  pnl_source = "unknown"  the broker history could not be read; pnl is None and the trade is NOT
                          counted in the entry gate or in strategy selection

Estimated P&L (from a stop level or a bar close) is never written: it would make the statistics look better
or worse than the account really did.

The dashboard reads it, and the entry gate and strategy selection use the closed trades with broker P&L.
Legacy engulfing trades write "open" lines only."""
from __future__ import annotations

import json
from typing import Any

from algolab.framework.montecarlo import entry_allowed
from algolab.ops import state as _state
from algolab.ops.state import now_utc

FILE = "journal.jsonl"
STATE_DIR = None      # optional override (tests); None means the shared state folder, read at call time


def _dir():
    return STATE_DIR if STATE_DIR is not None else _state.STATE_DIR


def _path():
    return _dir() / FILE


def _append(rec: dict[str, Any]) -> dict[str, Any]:
    _dir().mkdir(parents=True, exist_ok=True)
    rec = {"ts": now_utc().isoformat(timespec="seconds"), **rec}
    with _path().open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, sort_keys=True, default=str) + "\n")
        fh.flush()
    _CACHE["key"] = None
    return rec


# Parsed rows, kept while the file is unchanged. The file is append-only, so every write changes its size and
# mtime, and the next read parses again. Within one cycle the entry gate, the expectancy stats and each close
# use the same parse (audit 2026-12-16: the journal was parsed in full several times per cycle).
_CACHE: dict = {"key": None, "rows": []}


def _parse(path) -> list[dict[str, Any]]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue          # a torn line never blocks the reader
    return rows


def read(limit: int | None = None) -> list[dict[str, Any]]:
    path = _path()
    if not path.exists():
        return []
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime_ns)
    if _CACHE["key"] != key:
        _CACHE.update(key=key, rows=_parse(path))
    rows = list(_CACHE["rows"])           # a copy: callers may not change the cached list
    return rows[-limit:] if limit else rows


def record_open(*, source: str, strategy: str, symbol: str, side: str, ticket: int | None,
                lots: float, entry: float, sl: float, tp: float | None, setup: str | None = None,
                risk: float | None = None, attr: dict | None = None) -> dict:
    """setup: the setup a ladder child belongs to (its group_id). Children of one setup share it, so the
    entry gate's warm-up counts the setup once (see entry_gate). None for plain strategies.
    risk: the planned loss at the stop in ACCOUNT currency (lots x distance x contract size x rate). It is the
    unit of R (audit A5). None when the conversion is unknown: the trade then has no R and is not used."""
    return _append({"kind": "open", "source": source, "strategy": strategy, "symbol": symbol,
                    "side": side, "ticket": ticket, "lots": lots, "entry": entry, "sl": sl, "tp": tp,
                    "setup": setup, "risk": None if risk is None else float(risk),
                    "attr": attr})      # plan rev 3: MTF / HTF / LTF identity of the order (None for plain strategies)


def _open_for(ticket) -> dict | None:
    for row in reversed(read()):
        if row.get("kind") == "open" and row.get("ticket") == ticket:
            return row
    return None


def record_close(event: dict) -> dict:
    """event: {strategy, symbol, reason, price, ticket, pnl (broker realised P&L or None)}.
    Always writes a close line, so a closure can never disappear from the record."""
    opened = _open_for(event.get("ticket"))
    pnl = event.get("pnl")
    pnl = None if pnl is None else float(pnl)
    r = None
    risk = None if opened is None else opened.get("risk")
    if pnl is not None and risk is not None and float(risk) > 0:
        r = pnl / float(risk)                  # money over money: the same for every symbol (audit A5)
    return _append({"kind": "close", "strategy": event["strategy"], "symbol": event["symbol"],
                    "ticket": event.get("ticket"), "reason": event["reason"],
                    "price": float(event["price"]), "pnl": pnl, "r": r,
                    "pnl_source": "broker" if pnl is not None else "unknown",
                    "orphan": opened is None})


def usable_closes(rows: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Closed trades whose P&L is known from the broker."""
    rows = read() if rows is None else rows
    return [r for r in rows if r.get("kind") == "close" and r.get("pnl") is not None]


def closed_pnls(limit: int = 60) -> list[float]:
    return [float(r["pnl"]) for r in usable_closes()][-limit:]


def _setup_key(row: dict[str, Any]) -> str:
    """One key per setup: a ladder's children share the group's setup; a row without one is its own setup."""
    return str(row["setup"]) if row.get("setup") else f"ticket:{row.get('ticket')}"


Z_ONE_SIDED_95 = 1.6448536269514722


def expectancy_stats(rows: list[dict[str, Any]] | None = None, limit: int | None = None) -> dict[str, Any]:
    """Expectancy in R over the closed trades whose R is known (audit 2026-12-12).
    R = broker P&L / planned loss at the stop, so one R is the same risk on every symbol.
    expectancy_r is the mean R per trade. expectancy_lb_r is its one-sided 95 % lower bound
    (mean - z * sd / sqrt(n)): a positive value means the edge is not explained by luck alone."""
    closes = [r for r in usable_closes(rows) if r.get("r") is not None]
    rs = [float(r["r"]) for r in closes][-limit:] if limit else [float(r["r"]) for r in closes]
    n = len(rs)
    if n == 0:
        return {"n": 0, "win_rate": None, "expectancy_r": None, "expectancy_lb_r": None,
                "avg_win_r": None, "avg_loss_r": None, "profit_factor": None}
    wins = [x for x in rs if x > 0]
    losses = [x for x in rs if x <= 0]
    mean = sum(rs) / n
    sd = (sum((x - mean) ** 2 for x in rs) / (n - 1)) ** 0.5 if n > 1 else 0.0
    gross_loss = -sum(losses)
    return {"n": n, "win_rate": round(len(wins) / n, 4), "expectancy_r": round(mean, 4),
            "expectancy_lb_r": round(mean - Z_ONE_SIDED_95 * sd / n ** 0.5, 4),
            "avg_win_r": round(sum(wins) / len(wins), 4) if wins else None,
            "avg_loss_r": round(sum(losses) / len(losses), 4) if losses else None,
            "profit_factor": round(sum(wins) / gross_loss, 3) if gross_loss > 0 else None}


def entry_gate(cfg: dict | None) -> tuple[bool, str]:
    """Gate for new framework entries. Disabled -> allowed.
    Warm-up: until min_trades closes exist, up to warmup_entries opens are allowed. Without this the
    gate could never open, because closed trades only come from trades. After warm-up, entries need the
    lower bound of the recent win rate to clear min_lower_bound (see montecarlo.entry_allowed)."""
    if not cfg or not cfg.get("enabled"):
        return True, "entry gate off"
    rows = read()
    closes = usable_closes(rows)
    setups = {_setup_key(r) for r in rows if r.get("kind") == "open" and r.get("source") == "framework"}
    n_setups = len(setups)
    min_trades = int(cfg["min_trades"])
    if cfg.get("mode", "winrate") == "expectancy":
        return _expectancy_gate(cfg, rows, closes, n_setups)
    if len(closes) < min_trades:
        if n_setups < int(cfg["warmup_entries"]):
            return True, f"warm-up: {n_setups}/{cfg['warmup_entries']} entries, {len(closes)} closed"
        return False, f"entry gate: {len(closes)} closed trades, need {min_trades} before more entries"
    recent = [float(r["pnl"]) for r in closes][-int(cfg["window"]):]
    return entry_allowed(recent, min_trades=min_trades,
                         min_lower_bound=float(cfg["min_lower_bound"]))


def _expectancy_gate(cfg: dict, rows, closes, n_setups: int) -> tuple[bool, str]:
    """Expectancy mode (audit 2026-12-12): entries need the lower bound of the expectancy in R, over the last `window`
    closed trades with a known R, to reach min_expectancy_r. Warm-up works as in the win-rate mode."""
    min_trades = int(cfg["min_trades"])
    stats = expectancy_stats(rows, limit=int(cfg["window"]))
    n = stats["n"]
    if n < min_trades:
        if n_setups < int(cfg["warmup_entries"]):
            return True, f"warm-up: {n_setups}/{cfg['warmup_entries']} entries, {n} closed with R"
        return False, f"entry gate: {n} closed trades with R, need {min_trades} before more entries"
    lb = stats["expectancy_lb_r"]
    floor = float(cfg.get("min_expectancy_r", 0.0))
    if lb < floor:
        return False, (f"expectancy gate: lower bound {lb:+.3f} R over {n} trades is below {floor:+.3f} R "
                       f"(mean {stats['expectancy_r']:+.3f} R)")
    return True, f"expectancy lower bound {lb:+.3f} R over {n} trades meets {floor:+.3f} R"

