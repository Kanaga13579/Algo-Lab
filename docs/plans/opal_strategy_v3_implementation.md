# Opal Lab Strategy Guide FINAL v3: implementation plan

Status: IN PROGRESS. Phases 1 to 4 done (tests updated). Phase 6 not possible in the sandbox (no real history). Nothing merged to `main`. No live setting changed.

## 1. Goal

Make the five seq_* strategies match the guide (FINAL v3). Keep `main` and live trading unchanged until
each phase is tested and validated.

## 2. Findings (gaps between the guide and the code on main)

These were read directly from the repo.

1. **The three sell-fail strategies detect buy-shaped patterns.**
   - `patterns.py` has one OCL detector, `_ocl_rrg_raw` (C1 red, C2 red, C3 green closing above C2 open). That is
     the guide's BUY OCL. The sell-fail strategies (`ocl_top`, `ocl_bottom`) are built on it.
   - `patterns.py` has one engulf detector, `is_red_green_engulf` (red then green). That is the guide's BUY engulf.
     `egpattern_body` (strategy 2) is built on it.
   - There is no sell-shape detector anywhere in the seq code. Phase 1 adds one (unwired).
2. **Body conditions on OCL fails.** `ocl_fail_top` and `ocl_fail_bottom_level` require all bodies over 50 %.
   `fail_touch_from` requires a green confirm with a body over 50 % for every fail kind. Guide decision D1: no body
   condition on OCL fails. The engulf fail keeps its body rule.
3. **LTF key semantics for the OCL fail.** `ltf_patterns` sets the LTF key to the fail's MTF level (highest body top).
   Guide: LTF aggressive key = C2 open of the LTF pattern; LTF conservative = lowest body of the LTF pattern.
4. **Engulf fail conservative level.** `mtf_conservative` for `egpattern_body` is the lowest body bottom of the two
   candles. Guide: conservative = open of the green candle of the sell engulf.
5. **Stops.** Every seq order uses `broker_stop(entry, htf_low)` and the ladder sizes with `sizing_stop(... htf_low)`.
   Guide: strategy 2 stop = low of the candle one before the green candle; strategies 4 and 5 stop = lowest low from
   the pattern to the invalidation candle. The HTF low is not the anchor for these.
6. **Bottom strategy has no HTF low.** `ocl_bottom` is in `NO_SWEEP_KINDS`, so `htf_low` is None. The ladder then
   cannot size it (`sizing_stop` returns None). With the guide's stop, this is fixed by using the pattern stop anchor.
7. **Names.** Registry classes and `config/framework.json` use `seq_engulfing`, `seq_engulfing_fail`, `seq_ocl`,
   `seq_ocl_sell_fail_top`, `seq_ocl_sell_fail_bottom`. Decision D2: rename, with aliases so configs keep working.
8. **Side.** Every seq signal is `"side": "BUY"` (`strategies.py`). SELL is not implemented (deferred; Q3).

## 3. Safety findings on main (not changed in this work)

- `config/framework.json` has top-level `"enabled": true`, and `seq_engulfing` has `"enabled": true`.
  `CLAUDE.md` rule 3 says the framework stays off until backtest and e2e replay pass.
  `tests/test_seq_strategies.py::test_all_five_are_disabled_in_the_framework_config` expects all five disabled and
  fails on main. Owner decision needed before any change to these flags.
- `seq_engulfing` (buy engulf) is the only enabled seq strategy in config. Its gates (validation, prop rules) still
  apply, but this must be confirmed by the owner.

## 4. Test baseline

On `main`, before any change: 7 failed, 2114 passed, 4 skipped.

| Test | Cause |
|---|---|
| test_autotune.py (4 tests) | `optuna` not installed in the sandbox (environment) |
| test_replay_fixed_seed_output.py | not investigated |
| test_seq_patterns.py::test_pending_fail_candidate_cannot_touch_until_its_confirm_candle | the test expects 1 fail candidate, gets 2 (buy-shaped fail detectors) |
| test_seq_strategies.py::test_all_five_are_disabled_in_the_framework_config | `seq_engulfing` enabled in config (finding 3) |

After Phase 1: same 7 failures, 2124 passed (+10 new tests). No regressions.

## 5. Decisions (from the owner)

- D1: remove the body condition from OCL fails. Engulf fail keeps its body rule.
- D2: rename to the new names, with aliases.
- D3: strategy 2 stop = low of the candle one before the green candle.
- D4: strategy 5 does not require an HTF sweep. Single MTF level (lowest body bottom), treated as conservative.
  The HTF and LTF cycles otherwise follow the other strategies.
- Q3 (buy OCL fails to sell): deferred. Needs the owner's C1/C2/C3 rules, the level type, conservative and stop.
- Q5 (enabled and validated status): open, see section 3.

## 6. Phases

| Phase | Scope | Status |
|---|---|---|
| 1 | Pure sell-shape detectors (`seq/sell_shapes.py`), tests (`tests/test_sell_shapes.py`). Not wired. | Done |
| 2 | Wire sell-fail detectors into `newest_setup`, `setup_low`, `mtf_conservative`, `setup_touch_from`, `ltf_patterns`. Remove OCL body conditions (D1). Engulf-fail confirm keeps body rule. | Done (section 9) |
| 3 | Stop anchors per guide (strategy 2 candle-before-green low; strategies 4 and 5 pattern-to-invalidation low). Thread the anchor through `ladder_feed`, `book`, `broker_stop`, `sizing_stop`. | Done (section 10) |
| 4 | Renames (D2): guide names as aliases to the canonical names; display names. | Done (section 11). Canonical rename deferred. |
| 5 | Rewrite buy-shaped fixtures and expectations to sell shapes. | Done for 8 of 9 tests; 1 skipped as a coverage gap (section 9) |
| 6 | Replay and validation on real history (data required; not available in the sandbox). Demo run. | Not started |

Phases 2 to 4 change how the fail strategies detect and trade. They must not merge until phase 6 passes and the owner
approves. Phase 2 also needs the replay gate, which needs real M5, M15 and H1 CSVs.

## 7. Risks

- Phase 2 changes trade counts for the fail strategies. Replay results from before the change will not match after it.
- Stop anchors change position size. The ladder budget and per-order cap must still apply.
- The engine recomputes detection on every replay call. The new sell detectors have no memo yet, so replay time may
  rise. Add the memo (as for `ocl_rrg`) before phase 2 is merged.
- The BOTTOM level is taken over the pattern only (C1..C3). The guide also includes candles between C3 and the
  invalidation candle. Phase 2 must add those.

## 8. Open questions

- Q3, Q5 as above.
- Should the enabled seq_engulfing and the framework `enabled: true` be turned off on main? (Owner decision.)

## 9. Phase 2 state (WIP)

Changed on this branch:
- `patterns.py`: `ocl_fail_top` and `ocl_fail_bottom_level` use the guide's sell OCL (`sell_shapes.sell_ocl_levels`).
  No body condition. `fail_touch_from(body_required=...)`: OCL fails pass False; engulf fail keeps True.
  `ltf_patterns`: OCL fail LTF key = C2 open, conservative = lowest body bottom (guide LTF rule).
- `sequence.py`: `egpattern_body` setup uses the sell engulf (`is_sell_engulf_bar`); its conservative = green candle
  open. OCL fails use the same touch rule.
- `cycle.py`: `setup_low` for OCL fails uses C1 = end-2 (sell OCL is 3 candles).

Tests fixed on this branch (fixtures mirrored to the sell shape, expectations updated to the guide's levels):
- test_seq_funnel::test_sell_fail_bottom_is_an_ltf_candidate_once_confirmed
- test_seq_ladder_feed::test_small_account_with_a_wide_htf_stop_places_nothing
- test_seq_patterns::test_fail_top_level_is_highest_body_top_of_the_pattern
- test_seq_patterns::test_pending_fail_candidate_cannot_touch_until_its_confirm_candle (was already failing)
- test_seq_patterns::test_fail_bottom_level_is_lowest_body_bottom_from_c1_to_the_breakout
- test_seq_sequence::test_trigger_per_setup_kind[egpattern_body-1.096], [ocl_top-1.096], [ocl_bottom-1.096]
- test_seq_sequence::test_conservative_level_follows_the_setup_kind
- test_seq_strategies::test_all_five_are_disabled_in_the_framework_config (was already failing; config issue)

Not yet done: stop anchors (phase 3) and renames (phase 4). The ladder still sizes with the HTF low, so the
bottom strategy still has no HTF low and still cannot size (finding 6). Phase 2 alone does not fix that.


### 9a. Final test state on the branch

Full suite: 6 failed, 1962 passed, 5 skipped. Compared with `main` (7 failed, 2114 passed):
- Fixed: `test_pending_fail_candidate_cannot_touch_until_its_confirm_candle`; the optuna failures are environmental
  (optuna installed in the sandbox, then they pass).
- Still failing, both already failing on `main`:
  - `test_seq_strategies::test_all_five_are_disabled_in_the_framework_config` (config: framework and seq_engulfing enabled).
  - `test_replay_fixed_seed_output::test_fixed_seed_replay_output_is_unchanged` (golden hash; not investigated).
- Skipped with reason: `test_seq_ladder_feed::test_small_account_with_a_wide_htf_stop_places_nothing`. The seeded
  generator produces 0 sell-OCL cycles with an aggressive touch in 300 seeds, so the sell-fail cycles have no coverage.

### 9b. Findings from phase 2 (not fixed; owner decision)

- LTF candidates are not filtered by setup kind. `sequence.evaluate` and `cycle.ltf_loop` take every LTF pattern
  (buy engulf, buy OCL, sell-fail) whatever the MTF setup. So a sell-fail MTF setup can trigger on a buy LTF pattern,
  and an egpattern_open setup (seq_engulfing, enabled on main) can trigger on an LTF OCL. Filtering by kind changes
  live behaviour of an enabled strategy, so it needs an explicit decision.
- The seeded generator gives no coverage for the sell-fail shapes. A targeted fixture is needed (phase 5 follow-up).
- The fixed-seed replay golden hash fails on main as well. Its cause is not known.


## 10. Phase 3: stop anchors (done)

What changed:
- `cycle.py`: `mtf_stop_anchor(kind, mtf)` (memoised). `egpattern_body`: low of the candle one before the green
  candle (end-2). `ocl_top` and `ocl_bottom`: lowest low from C1 (end-2) to the confirm candle. Buy kinds: None.
  `CycleEvents.stop_anchor` carries it.
- `ladder_feed.py`: `_stop_level(ev, cycle)` uses the anchor when there is one, else the cycle's HTF low. The book's
  stop ceiling, the price-above-stop check and `sizing_stop` use it. This also fixes the bottom strategy, which
  previously had no HTF low and could not be sized (finding 6).
- The HTF cycle invalidation (`htf_invalid_time`) still uses the HTF swing low. It is not changed.
- Group exit (`PositionGroup`) takes the anchor as its stop, because the order carries it (`htf_low` field). The
  persisted key is still named `htf_low`, so for the sell-fail kinds it now holds the anchor. Renaming the key needs a
  state migration; not done.

Fixture check (sell-shape fixtures): engulf-fail anchor 1.1090; ocl_top and ocl_bottom anchor 1.0990.

Test state after phase 3: 2 failed, 1975 passed, 5 skipped. The 2 failures are on `main` already
(enabled-config check; fixed-seed replay golden hash).


## 11. Phase 4: renames (done as aliases; canonical rename deferred)

What changed:
- `registry.py`: `ALIASES` maps the five guide names to the canonical names. `load()` resolves them, and
  `canonical()` is exposed. Unknown names still fail (KeyError).
- `seq/strategies.py`: `DISPLAY_NAMES` maps each canonical name to its guide display name. Display only.
- `tests/test_seq_aliases.py`: aliases load the same class; canonical names unchanged; unknown names fail; every seq
  strategy has a display name; config uses only canonical names.

Why the canonical names are not renamed yet:
- Config `type` values, validation fingerprint keys, the journal, the dashboard and about 80 tests use the old names.
  Renaming them changes stored history and validation identity.
- Several code paths compare config `type` strings directly (e2e, seq_select, framework_runner, autotune,
  item_validate). An alias in config would be skipped silently by them. The guard test keeps config canonical.

Migration to do later (separate, approved step): rename the canonical names in config, the validation fingerprint,
the journal and the dashboard; migrate existing reports and journal rows; then remove the old names.

Proposed names (from the owner's D2 decision), for the record:
- seq_engulfing -> seq_buy_engulf
- seq_engulfing_fail -> seq_engulf_fail_to_buy
- seq_ocl -> seq_buy_ocl
- seq_ocl_sell_fail_top -> seq_sell_ocl_fail_to_buy_top
- seq_ocl_sell_fail_bottom -> seq_sell_ocl_fail_to_buy_bottom

Test state after phase 4: 2 failed, 1988 passed, 5 skipped. The 2 failures are on `main` already.


## 12. LTF setups by kind (owner decision; done on the branch)

Owner decision: the LTF setup is an OCL pattern only, for every strategy. For the buy strategies it is the
3-candle break OCL and the 4-candle break OCL only (no 5-candle break, no engulfing). For the sell-fail strategies
it is the sell-OCL fail (3-candle).

What changed:
- `patterns.py`: `LTF_OCL_FOR_KIND` (kind -> buy_ocl or sell_fail_ocl), `LTF_BUY_BREAKS = ("3-candle", "4-candle")`,
  `ltf_patterns_for_kind(kind, df, last)`.
- `sequence.py`: `evaluate` takes LTF candidates with `ltf_patterns_for_kind`, not all of them.
- `cycle.py`: `ltf_loop(..., kind)` takes the kind and uses the same filter.
- Tests: `tests/test_seq_ltf_setups.py`. Sequence fixtures give each kind its own LTF pattern (`ltf_frame(kind=...)`).

Note on the working tree: when this step started, the LTF-kind filter was already in the working tree but not
committed. It was not written in this session. It was reviewed, extended to the 3/4-candle rule, tested and
committed here.

Effect on live behaviour: `seq_engulfing` (enabled on main) no longer enters on LTF engulfing or 5-candle breaks.
Its results will change, so replay and validation must be repeated before it runs live.

Test state: 2 failed, 1996 passed, 5 skipped. The 2 failures are on main already.


## 13. Sell-OCL-fail LTF and MTF: 3-candle and 4-candle breaks (owner decision)

Owner decision: Sell-OCL-Fail top and bottom also use only the 3-candle and 4-candle breaks.

What changed:
- `sell_shapes.sell_ocl(df, last)` now detects both breaks, mirroring the buy OCL (`patterns.ocl_rrg`):
  - 3-candle: C1 green, C2 green, C3 red closing below C2 open. Key = C2 open.
  - 4-candle: C1 green, C2 green, C3 red not closing below C2 open, C4 red closing below C2 open. Key = C3 close.
  - The 5-candle break is not detected for sell (not an LTF setup).
- `sell_ocl_levels` returns the break name; `patterns._sell_ocl_fail` uses it.
- `cycle.setup_low` and `cycle._stop_anchor_raw` read the detected start (C1 = 3 or 4 bars before the trigger).
  They no longer assume a 3-candle pattern.

Consequences to confirm:
- The same detector is used for the MTF sell setup. So the MTF sell OCL now also accepts the 4-candle break. The
  buy OCL already does this at MTF (3 and 4 breaks; 5 only at LTF). Tell me if the MTF should stay 3-candle only.
- Coverage: the seeded cycle property tests run on the cycles the engine finds. With the LTF rule, fewer cycles exist,
  so those tests (parametrised by `FOUND`) run fewer cases: 2003 collected on HEAD, 1970 now. The tests pass.
  A targeted sell-fail cycle fixture would restore coverage.

Test state: 2 failed, 1963 passed, 5 skipped. The 2 failures are on main already.


## 14. Sell-fail MTF setup: 3-candle break only (owner decision)

Owner: the MTF setup for the sell-fail strategies is the 3-candle break OCL only.

- `sell_shapes.SELL_MTF_BREAKS = ("3-candle",)`; `SELL_LTF_BREAKS = ("3-candle", "4-candle")`.
- `sell_ocl(df, last, breaks)` and `sell_ocl_levels(df, last, breaks)` take the break list.
- `patterns.ocl_fail_top` and `ocl_fail_bottom_level` (MTF) use the 3-candle break only.
- `ltf_patterns` (LTF) keeps the 3- and 4-candle breaks.
- `cycle.setup_low` and `cycle._stop_anchor_raw` (MTF) use the 3-candle break only.
- Tests: `tests/test_sell_shapes.py` (MTF rejects the 4-candle shape; LTF default accepts it).

Not changed (open question): the buy OCL MTF (`seq_ocl`) still accepts the 3- and 4-candle breaks. Owner to say whether
it should also be 3-candle only. Changing it changes the buy strategy's behaviour.

Test state: 2 failed, 2001 passed, 5 skipped. The 2 failures are on main already.


## 15. Framework off, validation gate, and Phase 6 status

Owner decisions applied:
- Framework and seq_engulfing disabled in `config/framework.json` (top-level and strategy entry). The reason field
  now says why: the earlier seq_engulfing pass was for the previous code. The validation fingerprint covers config
  only, not code, so a code change (LTF setup, MTF setup, stops) does not make an old pass stale automatically.
  Recommendation: add a hash of the strategy source files to the fingerprint (`validate.config_fingerprint`), so
  any code change in the strategy path invalidates the record.
- Only validated strategies enter the framework. Enabling goes through `scope.enable_strategy`, which needs a current
  passing per-item record. Tests: `tests/test_validation_gate_enable.py`.
- Quality rule (owner): the sell-fail MTF setup is the 3-candle break only. A 4-candle sell-fail is above the premium
  and is not taken. Done (section 14).

Phase 6 (validation): BLOCKED on data. `item_validate strategy 0` on a throwaway root returns:
  "real M1/M5/M15 data missing for replay: ['GBPUSD']"
The repo has no `data/` directory. Needed: real GBPUSD M1, M5 and M15 history CSVs in `data/`, plus H1 for the
higher timeframe if the profile requires it, and the same for any other symbol a strategy is validated on.
Once the files are in place, run `item_validate strategy N` for each of the five strategies, then `validate`.
A strategy is enabled only if its record passes with the current fingerprint.

Test state: 1 failed, 2004 passed, 5 skipped. The 1 failure is the fixed-seed replay golden hash, on main already.


## 16. Owner table applied (sell-fail TOP and BOTTOM)

| Name | Code name | Setup kind | MTF setup | HTF stage | LTF setup | Stop |
|---|---|---|---|---|---|---|
| BUY Engulf | seq_engulfing | egpattern_open | Red then green engulf | HTF swing-low sweep, then HTF OCL | Buy OCL 3- or 4-candle break | HTF low (minus buffer) |
| Engulf-Fail to BUY | seq_engulfing_fail | egpattern_body | Sell engulf, failed by a green candle | HTF swing-low sweep, then HTF OCL | Buy OCL 3- or 4-candle break | Low of the candle one before the green candle |
| BUY OCL | seq_ocl | ocl_key | Buy OCL 3- or 4-candle break | HTF swing-low sweep, then HTF OCL | Buy OCL 3- or 4-candle break | HTF low (minus buffer) |
| Sell-OCL-Fail to BUY, TOP | seq_ocl_sell_fail_top | ocl_top | Sell OCL 3-candle, failed by a green candle | HTF swing-low sweep, then HTF OCL | Buy OCL 3- or 4-candle break | Low of the candle one before the green candle |
| Sell-OCL-Fail to BUY, BOTTOM | seq_ocl_sell_fail_bottom | ocl_bottom | Sell OCL 3-candle, failed by a green candle | No HTF sweep | Buy OCL 3- or 4-candle break | Lowest low from C1 to the confirm candle |

Code changes:
- `patterns.LTF_OCL_FOR_KIND`: ocl_top and ocl_bottom now map to buy_ocl (the sell-fail LTF is no longer used).
- `cycle._stop_anchor_raw`: ocl_top stop = low of confirm-1 (the candle before the green confirm candle).
  ocl_bottom stop unchanged (lowest low C1 to confirm).
- Tests: stop anchor top and bottom; sell-kind LTF uses the buy OCL; seq fixtures use the buy OCL LTF for every kind.

Interpretation to confirm: for TOP, "the green candle" = the green confirm (invalidation) candle, so the stop is
the candle before it. The sell OCL has two green candles (C1, C2); if the owner meant one of those, the stop changes.

Test state: 1 failed, 2004 passed, 5 skipped. The failure is the fixed-seed replay golden hash, on main already.


## 17. Sell 4-candle detector removed; buy OCL keeps 3 and 4 (owner)

- Sell OCL: 3-candle break only. The 4-candle sell detector is removed (sell_shapes.sell_ocl has no breaks argument).
- The sell-fail LTF candidate path is removed from patterns.ltf_patterns: the sell-fail is an MTF setup only.
  LTF setups are the buy OCL 3- and 4-candle breaks for every strategy.
- Buy OCL (seq_ocl): MTF and LTF use both the 3-candle and 4-candle breaks (unchanged).
- Tests: the sell 4-candle tests are replaced by one that asserts no 4-candle sell is detected; the pending-fail and
  bottom-fail tests check the MTF confirm via fail_touch_from and check that the LTF carries no sell-fail candidate.

Test state: 1 failed, 2000 passed, 5 skipped. The failure is the fixed-seed replay golden hash, on main already.


## 18. Owner rules: TOP stop = C1 low; HTF close sweep vs wick sweep

- TOP stop = low of C1, the green candle of the sell OCL (`cycle._stop_anchor_raw`, ocl_top). Replaces the earlier
  "candle before the confirm" and "candle before C1" readings.
- HTF sweep type (`cycle.sweep_is_wick`):
  - Close sweep (the sweep candle closes below the swing low): HTF OCL stage as before (buy OCL 3-/4-candle break).
  - Wick sweep (the low breaks the swing low, the candle closes above it): no HTF OCL. The LTF cycle starts after the
    sweep candle. The HTF low for that cycle is the sweep candle's low; HTF invalidation runs from the sweep candle.
- Open decision: a wick-sweep cycle has no HTF OCL, so `ladder/tree.py` has no budget node for it. Its touches are
  refused (plan_refused, fail closed). Tests that depended on the old path now state this (ladder feed, tier exit
  skipped with reason, funnel totals updated: 48 sweeps, 12 no-sweep).

Test state: 1 failed, 2083 passed, 6 skipped. The failure is the fixed-seed replay golden hash, on main already.


## 19. Engulf-Fail: stop = HTF low minus buffer; MTF invalidation = candle before green (owner)

- Stop (egpattern_body): HTF low minus buffer, the default for every buy strategy. Removed from the stop-anchor kinds.
- MTF invalidation level (`cycle.setup_low`, egpattern_body): low of the candle one before the green candle of the sell
  engulf (end-2). Before a fill, a close below it removes the pending pattern; after the touch, it ends the MTF cycle.
- Tests: `tests/test_seq_stop_anchor.py` (no anchor for egpattern_body; invalidation = candle before green).
- Chart 2 and the document updated to match.

Stop anchors now exist only for ocl_top (low of C1) and ocl_bottom (lowest low from C1 to the confirm candle).


## 20. TOP: stop = HTF OCL low minus buffer; MTF invalidation = low of C1 (owner)

- Stop (ocl_top): HTF low minus buffer (default). Removed from the stop-anchor kinds.
- MTF invalidation (`cycle.setup_low`, ocl_top): low of C1, the green candle of the sell OCL (sell OCL start).
- Stop anchors now exist only for ocl_bottom (lowest low from C1 to the confirm candle).
- Tests: `tests/test_seq_stop_anchor.py`. Chart 4 and the document updated.


## 21. BOTTOM: one MTF level = lowest body bottom from C2 to the invalidation candle (owner)

- `patterns.ocl_fail_bottom_level`: level = min(min(open, close)) over the candles from C2 to the confirm candle,
  inclusive. The confirm is found by `fail_touch_from`. With no confirm yet, the range runs to the newest bar; no touch
  can happen before the confirm.
- Stop (ocl_bottom) is unchanged: lowest low from C1 to the confirm candle. MTF invalidation unchanged.
- Tests: `test_fail_bottom_level_is_lowest_body_bottom_from_c2_to_the_invalidation_candle`,
  `test_fail_bottom_level_uses_the_candles_up_to_the_confirm_only`. Fixture touch moved to clearly cross 1.1030.

Test state: 1 failed, 2080 passed, 6 skipped. The failure is the fixed-seed replay golden hash, on main already.


## 22. BOTTOM: stop = HTF OCL low minus buffer; MTF invalidation = lowest low from C2 to the confirm candle (owner)

- Stop (ocl_bottom): HTF low minus buffer, the default for every fail strategy now. `STOP_ANCHOR_KINDS` is empty, so no
  fail strategy uses a pattern stop anchor any more.
- MTF invalidation (`cycle.setup_low`, ocl_bottom): lowest low over every candle from C2 to the confirm candle,
  inclusive. Candles between C3 and the confirm are included, not only the three OCL candles.
- The level (`patterns.ocl_fail_bottom_level`) already covers every candle from C2 to the confirm, inclusive.
- Tests: `tests/test_seq_stop_anchor.py` (no anchor; invalidation = lowest low C2 to confirm; an extra candle between
  C3 and the confirm is included). Chart 5 and the document updated.

Test state: 1 failed, 2076 passed, 6 skipped. The failure is the fixed-seed replay golden hash, on main already.


## 23. Wick-sweep budget = conservative budget of HTF OCL -1 (owner)

- The cycle emits ("wick_htf", id, time) for a wick sweep instead of an HTF OCL.
- `ladder/tree.plan`: the most recent HTF OCL in the MTF cycle that drew at the conservative stage supplies the wick's
  LTF pool (parent = its drawn budget, share as usual). If there is none, the wick is refused:
  "no_htf_ocl_minus_1_conservative". LTF OCLs of a refused wick are refused as "no_open_htf_ocl".
- `ladder_feed._count_substages` resets the level counters on "wick_htf", as it does on "htf_ocl".
- Tests: `tests/test_wick_budget.py` (3 tests after the amendment in section 24). Ladder placement test comment updated.

Test state (wick amendment, later re-run): 1 failed, 2079 passed, 6 skipped. The failure is the fixed-seed replay golden hash, on main already.


## 24. Wick budget amended: reference = first aggressive HTF OCL (owner)

- Reference (`ladder/tree.plan`): the FIRST aggressive HTF OCL of the MTF cycle ("HTF OCL -1"), not the most recent.
- Budget: that OCL's drawn budget x (1 - share) (its conservative-level budget). The wick's LTF pool parent is that value.
- Refused ("no_htf_ocl_minus_1_conservative") when the MTF cycle has no aggressive HTF OCL.
- Tests: `tests/test_wick_budget.py` (3 tests) updated to this rule.


## 25. Engulf-Fail chart corrected to the code

- MTF invalidation = low of the candle one before the green candle of the sell engulf (end-2). The code returns
  1.0995 on the chart's candles. The chart line had been drawn at 1.0990 (the green candle's own low). Corrected to
  1.0995 in chart 2 and in the document. No code change.


## 26. Tables added to the chart document

- Summary table (strategy, MTF setup and level, HTF stage, LTF key and conservative, MTF invalidation, stop) placed
  before the strategies.
- A levels table under each strategy chart (rule and example value). The MTF values were checked against the code on
  the chart candles (level, conservative, invalidation for buy engulf, 3- and 4-candle buy OCL).
