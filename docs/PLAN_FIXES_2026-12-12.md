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

## Round 4 (requested): ladder and live objects

Checked against the code, claim by claim:
- SlotGate refusals: confirmed. Refused OCLs returned (None, 0.0) with no reason and were not in the funnel.
  Fixed: `SlotGate.last_refusal` names the reason (aggressive_slots_full_waiting, pool_empty), and the funnel
  counts every refused OCL on the newest bar as `refused_<event>:<reason>`.
- Conservative count: NOT a defect in the owner's design. After a touch, unused aggressive budget passes down,
  and the pool draws conservative slots until empty (tests/test_ladder.py pins this, including that the total
  equals the parent budget). A cap at 2 would break that. I tried it and reverted it. The defect is the funnel,
  which named only slots 1 and 2. Fixed: every conservative and aggressive slot is counted by its number.
- HTF search: confirmed. `_htf_stage_raw` stopped at the first OCL whose key was not yet touched. Fixed: it keeps
  looking, so a second OCL formed while the first waits is seen. Effect on the synthetic fixture: 8 bars that had
  no sweep now have one (19 -> 11 bars without a sweep).
- buffer_room: confirmed supplied. The ladder context is built only when personal settings exist, and
  `personal_buffer_room()` is passed every time. A None value cannot reach `book.place`. A real zero (cap used up)
  is refused as `no_buffer_room` and counted.
- target_rr: the claim does not match the committed config. `risk.json` target_rr is 2.0, and the live runner
  passes personal.target_rr to the ladder. The strategy-level target_rr in framework.json is null but not used by
  the live path. While target_rr is null, aggressive orders are refused by design (fail closed).
- LTF concurrency: fixed. Touched LTF OCLs stay live until their own close below their low. New OCLs form on any bar
  (cooldown below the last invalidated low still applies). Pending OCLs are no longer dropped when another touches.
  The planner already tracks open LTF OCLs by id, so no planner change was needed.

NOT done in this round: MTF and HTF concurrency. The planner keeps one MTF gate (per MTF setup) and one HTF gate
(per HTF OCL) at a time (`htf = SlotGate(...)`, `htf = None` on htf_invalidated). Making them live together needs:
- one SlotGate per live MTF setup and per live HTF OCL, keyed by id, not one `mtf` and one `htf`;
- ltf_ocl events carrying their parent HTF OCL id, and htf_ocl events carrying their parent MTF setup id;
- run() to keep every touched MTF setup and every untouched-or-live HTF OCL, not only the newest.
This changes budget accounting at all three levels and needs its own parity and validation runs. It is the next
step, and it needs your go-ahead.

Tests: 2297 passed, 4 skipped. Replay pin unchanged.

## Round 5 (requested): floor rule for LTF, and MTF and HTF live until invalidated

- [x] LTF floor (item 6): a new LTF OCL must form below the low of the last invalidated LTF OCL, and that floor
  holds until the next invalidation. The old rule cleared the floor when an OCL formed.
- [x] HTF live until invalidated: `htf_cycles` returns every HTF OCL that is touched, not only the first one. A new
  HTF OCL must form below the low of the latest HTF OCL invalidated before it formed (the same floor rule). Each HTF
  OCL stays live until its own close below its low.
- [x] MTF live until invalidated: `mtf_touches` returns every touched MTF setup. Each stays live until its own
  invalidation. Its events are cut at that invalidation.
- [x] Planner: a budget gate per MTF setup and per HTF OCL, keyed by id. Events carry their parent ids. Events
  without ids keep the old meaning (one MTF, the latest HTF).
- [x] Allocation: the MTF setups in one evaluation share the allocation equally, so the total never exceeds it.
  Stateless, so the same events always give the same split.
- [x] An LTF OCL that forms in two HTF cycles belongs to the older cycle. The newer cycle drops it.
- [x] Test correction: `test_the_tree_never_budgets_more_than_the_allocation` summed every level. A level's budget is
  drawn from the one above it, so the same money was counted two or three times. It now checks the MTF draws and the
  LTF leaves (the orders), each within the allocation. Across 248 fixtures the worst leaf sum is 1.4 % and the worst
  MTF sum 1.8 %.
- Effects: the funnel's HTF sweeps on the fixture rose from 49 to 59 bars. Synthetic replay time rose from 8.5 s to
  9.8 s.
- Not verified: the replay pin passes unchanged, but this sample places no orders in either version, so it does not
  test the ladder. The new behaviour is covered by tests/test_live_objects.py and the funnel totals.
- Decisions for you:
  1. Equal split of the allocation across live MTF setups (alternative: weight by recency).
  2. An LTF OCL that forms under two live HTF OCLs belongs to the older one.
- Tests: 2875 passed, 4 skipped (full suite, final).

## Round 6 (owner rules): budget split, LTF as HTF, one HTF live, stop at HTF invalidation

Budget split (`ladder/tree.py` `SlotGate`):
- The aggressive / conservative ratio is an input: `aggressive_share_pct` in `config/risk.json` (60, owner bounds
  50-80), applied at every level. Values outside the bounds are refused, not clamped.
- MTF level: the aggressive part is split into 3 OCL slots; the conservative part into 2 OCL slots.
- HTF level (an LTF OCL's budget): 1 aggressive OCL, then the conservative level (1 slot).
- A conservative touch needs at least one aggressive OCL first. The unused aggressive slots move to the FIRST
  conservative OCL. Every conservative OCL has the same conservative slot.
- LTF entries: 1 aggressive entry (share of the LTF budget), then the conservative entry (the rest). If the
  aggressive entry never filled, its share moves to the conservative entry.
- The parts add up to the parent exactly. The tests that encoded the pool (draw until empty) were replaced.

Cycle (`seq/cycle.py`):
- HTF: one HTF OCL live at a time per MTF setup. It is live until its own invalidation. The next HTF OCL forms after
  that and below the invalidated low (the floor).
- LTF: one LTF OCL open at a time (pending or live). Its stop is the HTF invalidation, not its own. Its own
  invalidation ends its entries. The next LTF OCL forms below the invalidated LTF low (the floor, kept until the next
  invalidation). OCLs pending at an invalidation are dropped.
- MTF setups stay live until their own invalidation (unchanged). Each MTF setup id now carries its end bar, so two
  setups that touch on the same bar stay apart.

Tests: 2875 passed, 4 skipped. Replaced the pool-era tests (test_ladder case1-3, 5-7, share 0.8) with
`tests/test_budget_split.py`. Concurrency tests now assert one live OCL at a time.
Not verified: the replay pin still passes, but the synthetic sample places no orders, so it does not exercise the
budget split. Validate on real data.

## Round 7 (owner confirmation of the structure)

The owner's structure, checked against the code:
- MTF key level: 3 aggressive HTF OCLs. MTF conservative level: 2 HTF OCLs. (Code: matches, MTF 3+2.)
- HTF key level: 3 aggressive LTF OCLs. HTF conservative level: 2 LTF OCLs. (Code had 1+1. Fixed to 3+2.)
- LTF aggressive level: the aggressive share of the LTF budget. LTF conservative level: the remaining share. (Code: matches.)
- HTF and LTF each live until invalidated. An OCL formed while one is live is not valid for it, so it does not
  invalidate it and is not used. After an invalidation, a new OCL is used only if it is valid (formed below the
  invalidated low). (Code: matches. Covered by test_concurrent_objects and test_live_objects.)

Open point for the owner: an LTF OCL draws its HTF budget slot when it forms. If it is killed before its touch, that
slot is used up and not returned. A rule that returns it would change the budget design. Not changed here.

Tests: 2876 passed, 4 skipped.

## Round 8 (owner rule): no aggressive OCL is needed before a conservative touch

- A conservative touch is accepted at any level even if no aggressive OCL has formed. The whole aggressive budget
  then pools into the conservative side: the first conservative OCL takes its slot plus the pooled aggressive budget.
- Example (MTF level, 2.5 % allocation, 60/40): a touch with nothing formed, then two HTF OCLs. The first takes
  0.005 + 0.015 = 0.020; the second takes 0.005. Total 0.025.
- Tests: 2877 passed, 4 skipped.

## Round 9 (owner choice: option B): an LTF OCL draws its HTF slot when it goes live

- Forming an LTF OCL draws nothing. It is recorded as open, under its HTF OCL.
- Its HTF slot is drawn at its aggressive touch (when it goes live). The draw uses the HTF pool's aggressive slots
  (3) before the HTF conservative touch, and its conservative slots (2) after it, with the unused aggressive
  budget pooled to the first conservative OCL.
- A pattern killed before its touch uses no slot. Example: L1 forms and is killed; L2 forms, touches and gets slot 1.
- Refusals move to the touch: `htf_slots_used_or_not_armed` or `no_open_htf_ocl` at `ltf_agg_touch`. A conservative
  touch on an LTF OCL that is not live is refused (`not_live`).
- Funnel: the HTF ordinals and slots are counted at the aggressive touch, from its context.
- Tests: 2878 passed, 4 skipped. Restored two ratio tests that were dropped during the edit, and checked the test-name
  list against the last commit.
- Validate again on real data: the HTF slot timing changes which OCLs get a slot.

## Round 10 (owner rules): floor validity, sweep vs validation, broker level by ATR

- Floor validity relaxed. A new OCL is valid against the floor (the low of the last invalidated OCL) if its key is below
  the floor, or if its formation bar closes above the floor. Applies to HTF and LTF OCLs.
- Sweep and validation (clarified by owner):
  - A sweep is a wick through the swing low. A sweep does not invalidate. Kept as a wick.
  - Validation and invalidation are a candle CLOSE under the OCL low. This was already the rule in the HTF, MTF and LTF
    invalidation checks; confirmed, nothing changed.
  - An earlier edit in this round had made the sweep require a close. Reverted.
- Stops (`seq/stops.py` `stop_levels`):
  - Stop-loss level = HTF low - `sl_atr_mult` x ATR (default 0.5).
  - Broker level = stop-loss level - `broker_atr_mult` x ATR (default 1.0), so the broker level is always below the stop-loss.
  - One distance drives both lot sizing and the placed stop (distance = entry - broker level). Before, the sizing used one
    formula and the placed stop another, so the risk being sized was not the risk being placed.
  - Placeholders: the two multipliers and the ATR timeframe (the ATR passed to the ladder, the LTF ATR at the touch bar) are
    for the owner to confirm.
- Replay: re-pinned. The relaxed floor lets one LTF OCL go live in the sample: 1 order, net -11.05. With the strict floor it
  is 0 orders. Attributed by switching the floor back for one run.
- Tests: 2886 passed, 4 skipped. New: tests/test_owner_stop_and_validation.py.
- Validate again on real data.

## Round 11 (owner confirmed): multipliers 0.5 / 1.0, stop buffer from the HTF ATR

- Confirmed: sl_atr_mult 0.5, broker_atr_mult 1.0.
- The stop buffer now uses the HTF ATR, read at the bar of the HTF OCL (its key touch). Causal rolling mean, 14 bars
  (`atr_period`), computed on the HTF frame each signal.
- Effect: the stop is wider than with the LTF ATR. In the replay sample, the one order that the relaxed floor had let in
  is now refused by the per-cycle loss ceiling (planned loss over the ceiling). Replay: 0 orders. Re-pinned with the cause.
- Tests: 2886 passed, 4 skipped.

## Round 12 (owner, option A): a sweep is confirmed only if an OCL forms before a close under its low

- Sweep = a wick under the swing low (unchanged). Invalidation = a candle close under the OCL low (unchanged).
- New: the sweep is confirmed only if an OCL forms before the first candle that closes under the swing low (the void
  time). That close voids the sweep. The first OCL after a sweep must form before the void time. Later OCLs in the chain
  start from an invalidation and are not limited by it.
- Example: OCL low 1.1000. Bar S wicks to 1.0992 and closes 1.1006 (sweep). Bar N closes 1.0990 (void). No OCL forms
  before N, so nothing confirmed and nothing traded.
- Tests: tests/test_sweep_confirmation.py. Funnel totals on the fixture: 31 sweep bars (was 59); 28 voided.
- Replay pin unchanged. Full suite: 2342 passed, 4 skipped.
- HTF ATR for the stop (owner, confirmed): already on the branch (commit 1ff3a35), read at the HTF OCL's key bar.
