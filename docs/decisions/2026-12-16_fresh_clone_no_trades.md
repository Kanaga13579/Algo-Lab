# 2026-12-16: why a fresh clone takes no trades, and the fixes

## Findings (read from the code, not from a live run)

1. Automation is off until Start: `state/automation.json` is missing and `state/` is git-ignored.
2. Validation fails: `reports/validation.json` is git-ignored. `validation_gate()` then blocks entries, and
   `run_framework` skips `bot.run_once()`, so no signal is even evaluated and the logs are silent.
3. Validation cannot run: the M1, M5 and M15 CSVs in `data/` are git-ignored, so `framework_replay()` refuses.
   The old config still said `enabled: true` and cited a pass that exists only on the author's machine.
4. DRY_RUN defaults to true (`.env.example`, profile), so signals are logged as "dry run" and no order is sent.
5. Linux interval mismatch: `algolab-framework.service` declared `ALGOLAB_CYCLE_MINUTES=5` while the config expects
   1 minute on M1. `check_interval()` refused every cycle before MT5 was touched. The timer also ran every 5 minutes.
6. Codespace: `codespace_scheduler.sh` ran every 5 minutes, so it saw only one M1 bar in five. With
   `catch_up_bars = 3`, most short setups were never offered.
7. Strategies are BUY-only: `_ladder_signals()` hard-codes BUY. This is a design fact, not a fault; the FAIL kinds
   are BUY setups by owner decision.
8. `seq_engulfing` had no `symbol` key while its note said "GBPUSD only", so it ran on every enabled symbol.

## Cost hotspots (ranked by reading)

- A new Python process and a new MT5 session every cycle (the Codespace scheduler).
- The journal parsed in full two to three times per cycle, and it grows without limit.
- The code fingerprint read and hashed about 100 source files on every cycle.
- The traded-signal key file read once per key.
- Exposure recomputed twice per personal-cap check, and `open_positions` queried twice per cycle. Not changed here:
  both feed fail-closed risk and order-count checks, and changing them needs a separate review.

## Changes made

- `config/framework.json`: `enabled` set to false, reason updated, `symbol: "GBPUSD"` added to `seq_engulfing`.
- `deploy/systemd/algolab-framework.service`: `ALGOLAB_CYCLE_MINUTES=1`. `algolab-framework.timer`: every minute, 30 s after the bar.
- `scripts/codespace_scheduler.sh`: reads the interval from config, aligns to the bar, and runs `pipeline --loop`
  while automation is on (one Python and one MT5 session for the session). A single cycle runs otherwise.
- `scripts/codespace.sh`: the start message no longer says "every 5 minutes".
- `src/algolab/live/pipeline.py`: the cycle report has `blocked_by`, and a rate-limited alert is sent when entries are
  blocked while automation is on.
- `src/algolab/ops/journal.py`: parsed rows cached per file state (size and mtime), reset on every append.
- `src/algolab/backtest/validate.py`: code fingerprint reused while every hashed file keeps its size and mtime.
- `src/algolab/live/framework_runner.py`: traded-signal keys read once per cycle. Each change is written to the file
  before the in-memory list changes.

## Not verified

No live MT5 run and no measurement of the new timings. Read `state/framework_last_cycle.json` (`timing_ms`, `mt5`
call counts) after one cycle on the Codespace to measure the effect.
