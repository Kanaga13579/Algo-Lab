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
