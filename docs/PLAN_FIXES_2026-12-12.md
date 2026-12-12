# Plan: safety and consistency fixes (2026-12-12)

Written before the code changes, as CLAUDE.md asks. Status is updated as each step lands.

## Baseline (head 0acdd37)
- Tests: 2118 passed, 4 skipped, 3 failed (before any change).
- Failures traced:
  - `test_all_five_are_disabled_in_the_framework_config`: the owner enabled seq_engulfing trial 9 in
    `8ae01f0` (Dec 9). The test encodes the older policy. Test drift.
  - `test_pending_fail_candidate_cannot_touch_until_its_confirm_candle`: commit `8dd0684` added the sell-fail
    bottom LTF candidate, which carries the same `level` key. The test filter is too broad. Test drift.
  - `test_fixed_seed_replay_output_is_unchanged`: the pin predates `8ae01f0` (config) and `e0abdd2`/`abde3b2`
    (Hilega-Milega gate, owner decisions). The replay trade count went from 3 to 1 on the same seed. Expected
    from the owner's filter, not a code fault. The pin must be re-set with that cause recorded.

## Findings to fix now
1. **Validation does not cover code.** `config_fingerprint()` hashes config files only. Code changes after the
   Dec 9 validation (HM gate, bottom candidate, counters) leave the report "valid". Fix: add a hash of
   `src/algolab/framework/**` and `src/algolab/backtest/**` to the fingerprint. Result: the current gate blocks
   new entries until `algolab validate` is re-run. This is the intended fail-closed behaviour.
2. **Fail-type setups produce BUY orders.** `strategies.py` `_ladder_signals` hard-codes `side: BUY`. The kinds
   in `sequence.FAIL_KINDS` (egpattern_body, ocl_top, ocl_bottom) are not BUY setups. Fix (fail closed): these
   kinds produce no orders until a SELL path exists and is validated.
3. **Scheduler default disagrees with config.** `register_framework_task.ps1` defaults to 5 min. The framework
   expects `cycle_interval_minutes` (1). Fix: the default is read from `config/framework.json`.
4. **Dashboard loop pause ignores the interval.** `pipeline.py` `DEFAULT_PAUSE_SECONDS = 300`. Fix: the default
   pause is `cycle_interval_minutes` x 60 when readable, else 300. `--pause` still overrides it.
5. **Test drift (3 tests above).** Update tests to the current, owner-approved policy. Do not weaken checks on
   the four disabled strategies.

## Explicitly not changed here (need an owner decision and validation)
- Only the newest closed LTF bar can become an order (`ladder_feed.py`). Changing it changes trades.
- Live reads 300 bars per timeframe (`SeqStrategy` default `count`), replay reads 6000. Changing it changes live
  decisions and load.
- Journal entry gate is global and win-rate based. Changing its scope changes trade gating.
- A rejected setup is consumed before the gate runs (`bot.py`). Changing it changes trade counts.
- Stage timers, adapter config caching, DST offset alert. Performance and monitoring work; separate phase.

## Steps and status
- [x] Plan written
- [x] Fix 1 (validation covers code) + test
- [x] Fix 2 (fail-type kinds emit no orders) + test
- [x] Fix 3 (scheduler default from config)
- [x] Fix 4 (dashboard loop pause from config) + test
- [x] Fix 5 (test drift; replay pin re-set with cause)
- [x] Full test run: 2131 passed, 4 skipped (baseline was 2118 passed, 3 failed)
- [ ] Commit, push, zip

## Round 2 (requested): window parity, expectancy, catch-up and release

- [x] Window parity: `window_bars` (framework.json, 300). Live and replay both build strategies in `build_bot`,
  so both read the same window. Correction to an earlier claim: the replay also reads only `count` bars per
  candle request (SimBroker.candles), so live and replay already matched; 6000 is the simulated history length.
- [x] Expectancy in R: `journal.expectancy_stats` (mean R, 95 % lower bound, win rate, profit factor). The entry
  gate has a new mode `expectancy` (lower bound of R must reach `min_expectancy_r`). The win-rate mode remains.
  Each cycle result reports the expectancy.
- [x] Setup release (item 4): a refusal for a transient reason (spread, slots, margin, prop, session, entry gate)
  releases the setup keys, so a later cycle may offer it again. Errors, dry runs and final refusals stay marked.
- [x] Catch-up (item 5): ladder orders are offered on the newest closed bar and on `catch_up_bars - 1` earlier
  bars, while the newest close is within `catch_up_max_atr` ATR of the level. A ladder order's key is its own
  identity (OCL and price), not the bar, so it is not traded twice.
- [x] Validation fingerprint covers `window_bars` and `entry_gate` (both change trades).
- Tests: 2140 passed, 4 skipped (full suite, replay test run separately: passed unchanged).
- Not done: the dry-run speed (per-cycle full rebuild, per-call config reads, fresh MT5 session each cycle).

## Round 3 (requested): count per event, LTF incremental, dry-run fixes

- [x] Count per event: the funnel's gate and sub-stage counts are now distinct events (each event counted once,
  keyed by its touch time, sweep key, LTF OCL id or order key). The per-bar counts are kept under `per_bar`.
  Example: the synthetic run had 2831 per-bar MTF hits for 52 distinct MTF setups.
- [x] LTF incremental: each LTF loop is kept per setup (key: the setup's HTF key time and low, and the invalidation
  times) and advanced one bar at a time. Each bar is processed once. A kept run survives a sliding window; a fresh
  run over the full history gives the same events (tests/test_ltf_incremental.py). The old single-call loop and
  the new fresh loop agree on 40 random cases (365 events, 0 mismatches).
  - Semantics change: the LTF state now covers the time since the setup started, not the last `count` bars.
    Results change when a window slides. The replay pin is unchanged on the sample.
  - Restart: the kept state is in memory. After a restart the loop starts from the current window, so results can
    differ from a process that never restarted. Persisting the run state is the next step.
- [x] Dry run:
  - Stage timers and per-call broker counts go into framework_last_cycle.json (`timing_ms`, `mt5`).
  - One terminal connection is kept for the whole loop; a failed cycle closes it, so the next cycle reconnects.
  - The symbol is selected once per session, and the broker offset is reused within a session (1 h).
  - Measured and not changed: config reads cost about 21 us per call, and the fingerprint about 3 ms per cycle
    (the first-call figure of 57 ms included the import). Skipping unchanged state writes was tried and reverted:
    it broke the documented rule that live writes always happen, and the saving is small.
- Tests: 2148 passed, 4 skipped (full suite). The replay pin passes unchanged.
