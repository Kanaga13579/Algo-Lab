"""Summarise the last live cycle from state/framework_last_cycle.json: where the time went and how many broker
calls it made. Read-only. Run after one cycle on the real terminal (Codespace or VPS):

    python scripts/cycle_timing.py                 # the default state file
    python scripts/cycle_timing.py path/to/file.json

Audit 2026-12-16: the cycle already writes timing_ms (per phase) and mt5 (calls and milliseconds per broker call)
to the report. This prints them as a table, so a before and after comparison is one command each."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "state" / "framework_last_cycle.json"


def summarise(report: dict) -> str:
    if "error" in report:
        return f"last cycle failed: {report['error']} (ts {report.get('ts', '?')})"
    lines = [f"cycle at {report.get('ts', '?')}  dry_run={report.get('dry_run')}  "
             f"may_trade={report.get('may_trade')}"]
    if report.get("blocked_by"):
        lines.append(f"entries blocked by: {report['blocked_by']}")
    timing = report.get("timing_ms") or {}
    total = sum(float(v) for v in timing.values())
    lines.append("")
    lines.append(f"{'phase':<22}{'ms':>10}{'share':>9}")
    for name, ms in sorted(timing.items(), key=lambda kv: -float(kv[1])):
        share = (float(ms) / total * 100.0) if total else 0.0
        lines.append(f"{name:<22}{float(ms):>10.1f}{share:>8.1f}%")
    lines.append(f"{'total':<22}{total:>10.1f}")
    mt5 = report.get("mt5") or {}
    calls = mt5.get("calls") or {}
    ms = mt5.get("ms") or {}
    lines.append("")
    lines.append(f"{'broker call':<26}{'count':>7}{'ms':>12}")
    for name in sorted(calls, key=lambda k: -calls[k]):
        lines.append(f"{name:<26}{calls[name]:>7}{float(ms.get(name, 0.0)):>12.1f}")
    lines.append(f"{'all calls':<26}{sum(calls.values()):>7}{sum(float(v) for v in ms.values()):>12.1f}")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    path = Path(argv[1]) if len(argv) > 1 else DEFAULT
    if not path.exists():
        print(f"no cycle report at {path}: run one cycle first", file=sys.stderr)
        return 1
    print(summarise(json.loads(path.read_text(encoding="utf-8"))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
