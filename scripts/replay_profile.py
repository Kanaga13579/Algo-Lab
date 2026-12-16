"""Where the replay's time goes, by stage, on simulated data for the five seq_* strategies (read-only).

    PYTHONPATH=src python scripts/replay_profile.py [--bars 2000] [--symbols EURUSD]

Every number is wall-clock time from a timer around one function. The rows are inclusive: a row can contain
another row (for example the strategy signal row contains the scan rows). The per-stage table is for reading the
breakdown; do not add the rows together. Added 2026-12-16 with the replay speed work."""
from __future__ import annotations

import argparse
import asyncio
import collections
import functools
import logging
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _install(acc: dict, calls: collections.Counter) -> None:
    """Wrap each stage in place. Targets are looked up on their module or class at call time, so a wrapper placed
    here is the one the replay calls."""
    import algolab.framework.strategies.seq.cycle as cy
    import algolab.framework.strategies.seq.strategies as sg
    import algolab.framework.bot as bm
    import algolab.live.framework_runner as fr
    import algolab.ops.state as st

    targets = [
        ("strategy signal (per bar, all five)", sg.SeqStrategy, "signal_frames"),
        ("  scan: cycle.run (per setup kind)", cy, "run"),
        ("    scan: LTF loop", cy, "ltf_loop"),
        ("    scan: HTF sweep", cy, "first_sweep_after"),
        ("    scan: HTF OCL stage", cy, "htf_stage"),
        ("    scan: MTF conservative touch", cy, "mtf_cons_touch_time"),
        ("  ATR (incremental)", sg, "_incremental_atr"),
        ("bot run_once (signals and orders)", bm.Bot, "run_once"),
        ("build_bot (strategies rebuilt per bar)", fr, "build_bot"),
        ("state writes (per bar)", st, "write_json"),
    ]
    for label, obj, name in targets:
        fn = getattr(obj, name)

        def make(fn=fn, label=label):
            if asyncio.iscoroutinefunction(fn):          # async stages (run_once) must be awaited inside the timer
                @functools.wraps(fn)
                async def aw(*a, **k):
                    t = time.perf_counter()
                    try:
                        return await fn(*a, **k)
                    finally:
                        acc[label] += time.perf_counter() - t
                        calls[label] += 1
                return aw

            @functools.wraps(fn)
            def w(*a, **k):
                t = time.perf_counter()
                try:
                    return fn(*a, **k)
                finally:
                    acc[label] += time.perf_counter() - t
                    calls[label] += 1
            return w
        setattr(obj, name, make())
        if name == "write_json":                         # framework_runner imports write_json by name
            setattr(fr, name, getattr(obj, name))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="replay_profile")
    ap.add_argument("--bars", type=int, default=2000)
    ap.add_argument("--symbols", default="EURUSD")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args(argv)
    logging.disable(logging.CRITICAL)
    sys.path.insert(0, str(ROOT / "src"))
    from algolab.backtest.validate import SEQ_TYPES
    from algolab.framework import e2e

    acc: collections.defaultdict = collections.defaultdict(float)
    calls: collections.Counter = collections.Counter()
    _install(acc, calls)
    out = Path(tempfile.mkdtemp(prefix="replay_profile_"))
    t0 = time.perf_counter()
    rep = e2e.run_e2e([s.strip() for s in args.symbols.split(",") if s.strip()], bars=args.bars, seed=args.seed,
                      data_dir=None, out_dir=out, strategy_types=tuple(SEQ_TYPES))
    wall = time.perf_counter() - t0
    print(f"simulated replay: {args.bars} bars, {args.symbols}, five seq strategies, wall clock {wall:.1f} s")
    print(f"{'stage (inclusive)':<42}{'seconds':>10}{'share':>8}{'calls':>9}")
    for label, secs in sorted(acc.items(), key=lambda kv: -kv[1]):
        print(f"{label:<42}{secs:>10.2f}{100 * secs / wall:>7.1f}%{calls[label]:>9}")
    print(f"result: orders {rep.get('orders')}, trades {rep.get('trades')}, net {rep.get('net')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
