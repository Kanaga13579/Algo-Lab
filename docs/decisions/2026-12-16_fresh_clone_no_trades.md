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

## Follow-up (same day): the deferred items

- **Order count (`framework/bot.py`).** The Bot reads `open_positions` once per run, not once per order. Each fill
  booked in the run adds one to the count. An unknown count refuses (fail closed). An error from the broker, or a
  refusal from the entry executor, clears the count so the next order reads the broker again. Each Bot is built once
  per cycle, so the count never outlives its cycle.
- **Exposure math (`live/framework_runner.py`).** `exposure_per_symbol()` makes one pass over the groups and
  tracked positions. `total_exposure()` and `symbol_exposure()` derive the portfolio and per-symbol figures from it,
  and `open_exposure()` is kept as the same public function. `personal_entry_check()` now uses one pass instead of two.
  Unknown risk still gives infinity, so the check still fails closed. `tests/test_order_count_and_exposure.py` compares
  the new code with the original two-pass logic on finite and unknown inputs.
- **Timings.** The sandbox has no MT5 terminal, so nothing here is measured live. `scripts/cycle_timing.py` prints the
  phase timings and the broker call counts from `state/framework_last_cycle.json`. Compare `positions_get` before and
  after this change on the Codespace: it should drop by one per order placed in a cycle.

## Follow-up: ocl_bottom conservative touch

`mtf_conservative()` had no branch for `ocl_bottom`, so its MTF conservative touch never fired. Its MTF level could
use only the three aggressive slots, and every order it placed was tagged aggressive. It now uses the OCL's
conservative level (lowest body bottom of the pattern), the same rule as `ocl_key`.

Owner check: for a 3-candle break the conservative level equals the setup level, so the conservative touch is a
retest of the same price after the first touch. For a 4-candle break the level includes the break candle and the
conservative level does not, so they differ. Confirm this is the intended rule.

## Follow-up: sell-fail OCL rules (owner, 2026-12-16)

These replace the earlier detection for `seq_ocl_sell_fail_top` and `seq_ocl_sell_fail_bottom`. Both are BUY setups.

- **Shape (both kinds):** C2 green, C3 red, C3 closes below the open of C2. C1 is any candle for the top kind.
- **Top:** bodies of C2 and C3 over 50 %. Level = highest body top of C2 to C3. Conservative = open of C2.
- **Bottom:** bodies of C1, C2 and the break candle C3 over 50 %. Level = lowest body bottom from C1 to the break
  candle. No aggressive phase: the conservative touch is the touch itself, so every OCL it produces is conservative
  (trail exit). Conservative level = the setup level.
- **Confirm (both kinds):** the first close above the highest body top of C2 to C3 must be a green candle with a body
  over 50 %. Any other first close voids the setup. Until one closes above it, the setup is pending.
- **Only 3-candle breaks** for these kinds. The earlier 4-candle break is removed.

Assumptions to confirm with the owner: (1) the confirm candle keeps the green-candle rule from the earlier fail rule;
(2) the bottom kind uses the same confirm level as the top kind; (3) the 4-candle break is dropped for these kinds.

Tests updated to the new shape: `seq_fixtures.py` (SF_C1, SF_C2, SF_C3, SF_CONFIRM), `test_seq_patterns.py`,
`test_seq_funnel.py`, `test_seq_mtf_conservative_ocl_bottom.py`, `test_seq_sequence.py`, `test_seq_ladder_feed.py`
(the small-account case now checks LadderBook directly, because synthetic bars do not produce a ladder order).

## Correction: C1 colour and the bottom level (owner, 2026-12-16)

- **Shape (both kinds), corrected:** C1 green, C2 green, C3 red, C3 closes below the open of C2.
- **Top:** bodies of C2 and C3 over 50 %. C1 is checked for colour only. Level = highest body top of C2 to C3.
- **Bottom:** bodies of C2 and C3 over 50 %. C1 is checked for colour only (its body is not checked). Level = lowest
  body bottom from C1 to the break candle C3. Conservative = the same level.
- Confirm rule and the no-aggressive-phase rule for the bottom are unchanged.

## Sell-fail top: two levels (owner, 2026-12-16)

- **Aggressive level:** highest body top of C2 to C3. The first touch uses it.
- **Conservative level:** open of C2. A later, separate touch uses it.

The code already did this. `ocl_fail_top` returns the aggressive level, and `mtf_conservative` returns C2's open.
`tests/test_seq_sell_fail_top_two_levels.py` pins both values and the order of the two touches.

## Hilega-Milega on/off per strategy (owner, 2026-12-16)

- `SeqStrategy` takes `hm_gate` (default true; only a real bool is accepted). When false, the MTF Hilega-Milega
  check is not run. Nothing else in the funnel changes.
- `config/framework.json`: each of the five seq_* entries has `"hm_gate": true` in its params (the behaviour before).
- Trade setup (dashboard, `live.html` and `trade_setup.py`): one On/Off button per seq strategy. A change is saved
  with the other setup fields, audited to `state/setup_changes.jsonl` as `hm_gate:<strategy>`, and marks the last
  validation stale (`needs_validate`), because the strategy params change the config fingerprint.
- Tests: `tests/test_trade_setup.py` (read, save, stale flag, audit, refusals) and `tests/test_seq_strategies.py`
  (default on, non-bool refused, the HM call is skipped when off).
