# Plan: dry-run speed, trade-log R, event counters, seq_select speed

Rev 3 · 2026-12-14 · Status: phases 0, 1, 2, 4 done and tested. Phase 3 deferred. Phase 5 (funnel, rev 2.1) and attribution (rev 3) done. Phases 5 and 6 of rev 2 not started. Package: Algo-Lab_rev8.zip.

## 0. Decisions (owner, rev 2)

1. Phase 3: approved in principle, but deferred (see §4) after the audit below.
2. Event counters: replay only for now. Live persistence not added.
3. Parallel symbols (Phase 6): deferred.
4. Delivery: a zip of the working tree (no push to GitHub).

## 1. Baseline (measured on this machine, before any change)

- `python -m algolab.framework.e2e --symbols EURUSD --bars 3000`: 2 min 58 s, 21 trades, net −20.14, PASS. Reference saved as `e2e_baseline.json`.
- Full test suite before changes: 2,342 passed, 4 skipped.
- Profile (800 bars, cumulative): candle copies ~20 s, `newest_orders` ~24 s, `cycle.run` ~23 s, HTF ATR ~9 s, state writes ~8 s.

## 2. Results after changes

| Item | Result |
|---|---|
| Trade log R (Phase 1) | Every replay trade now has `risk` (planned loss at the stop, account currency) and `r` = pnl / risk. 21 of 21 trades match the baseline on every other field. |
| HTF ATR cache (Phase 2) | Incremental, shared per (symbol, HTF, period). Trade log identical, so the ATR values are unchanged. |
| e2e time (Phase 2 plus others) | 2 min 12 s, down from 2 min 58 s (about 26 % less) on the same machine. |
| Event counters (Phase 4) | All five seq strategies report counts per (strategy, entry index, symbol). Counts reconcile: signals = executed + duplicate + refused + order_error, checked for every strategy. Plain strategies (scalp, discovered, engulfing) use the same `Bot.run_once` path, so they get counts too; not yet exercised in a replay run. |
| Tests | 7 new tests in `tests/test_rev2_r_atr_counters.py` pass. Full suite after changes: 2,348 passed, 4 skipped, with one pin updated (see §5). |

## 3. Files changed

- `src/algolab/ops/risk_units.py` (new): shared planned-risk and R formulas.
- `src/algolab/framework/replay.py`: `SimBroker` stores planned risk at open; trades get `risk` and `r`; `run_replay` sums event counts.
- `src/algolab/live/framework_runner.py`: live planned risk uses the shared helper; HTF ATR cache shared per symbol; `run_framework` returns this cycle's event counts.
- `src/algolab/framework/strategies/seq/strategies.py`: `_incremental_atr` shared by the LTF and HTF maps; `htf_atr_cache` per strategy.
- `src/algolab/framework/bot.py`: `event_counts` counted in `run_once` for every strategy.
- `src/algolab/framework/e2e.py`: report key `event_counts`.
- `tests/test_replay_fixed_seed_output.py`: pin excludes the reporting-only fields (§5).
- `tests/test_rev2_r_atr_counters.py` (new).

## 4. Phase 3 (candle reads): deferred, with reason

The safe copy-free version needs every caller to be proven read-only. `live/positions.py` calls `ad.candles` directly (outside `CandleCache`), and the scanner adds columns to frames. The pandas version here is 3.0, while the project pins `<3`, so copy-on-write cannot be relied on. The saving available without that risk is small. Re-open only with a mutation test and a pandas pin decision.

## 5. Pin change (explained)

`test_fixed_seed_replay_output_is_unchanged` hashes the whole replay report. The digest changed only because of the new reporting fields. Checked: with `event_counts`, `risk` and `r` removed, the digest equals the original pin exactly, so every decision is unchanged. The test now excludes those three fields, so the original pinned value still guards the output.

## 6. seq_select: where the time goes

Measured on one candidate (`seq_ocl`, EURUSD, H1/M15/M5, synthetic window, 950 replayed bars):

- Total 20.2 s, about 21 ms per bar.
- `run_framework` is called once per bar. `signal_frames` takes 17.7 s of 20.2 s.
- `cycle.run` takes 14.0 s (483 calls, about 29 ms each).
- Inside it: `mtf_cons_touch_time` 5.2 s (12,164 calls) and `first_sweep_after` 4.7 s (11,343 calls).
- `copy.deepcopy` of the window costs 2 ms per candidate. Not a bottleneck, so not changed.

Why it is slow: cost ≈ candidates × bars × ~21 ms. Real history is much longer than the synthetic window, so a full run takes hours. The main cost is repeated scans, and the existing memo compares frame content bar by bar on each lookup.

Ranked recommendations (exact first; each must keep the seq_select result identical):

1. **Hash each closed frame once** (exact). Compute a digest of the closed HTF/MTF frames once per new bar, and key the existing scan memo on it. This removes the O(n) comparisons behind the 12k lookups. Expected: the largest single saving.
2. **Cache the HTF/MTF part of `cycle.run`** (exact). Its output depends only on closed HTF and MTF bars, which change every 3 to 12 LTF bars. Only the LTF loop needs to run on each bar.
3. **Screen candidates before replay** (exact). A candidate with zero MTF setups cannot place an order, so it has zero trades and fails `min_trades` anyway. A signal-only pass can skip its full replay.
4. **Skip idle bars** (needs proof). Bars with no open position and no pending setup could skip `run_framework`. Exact only if that call is a no-op there. Requires a parity test over a full seq_select run before adoption.
5. **Do not** run all five kinds in one shared replay. Positions share `max_open` and the prop state, so results would change. Not an exact speedup.
6. **Workers**: the process pool already exists. Set the default to physical cores, minus one on a shared machine.

Estimate for planning only (measure on real data before relying on it): time per run ≈ candidates × replayed bars × 21 ms ÷ workers. Recommendations 1 and 2 target most of the 21 ms.

Next step for seq_select (not started): implement recommendation 1, then check that `seq_select_results.json` is unchanged on the same data.

## 7. Known issues found, not fixed here

- XAUUSD uses the FX spread in `config/backtest.json`.
- The M1 spread gate with a flat 0.00012 spread (USDJPY refusals).
- EURGBP alone fails in `live/sizing.py` without a USD companion pair.
- The photo's fsync commit `cfaf1d3` and its branch do not exist in `kanaga13579/Algo-Lab` (checked).
- The photo's "300 bars needed for Wilder's EMA" claim is wrong: the ATR is a simple 14-bar average.

## 8. Risks

- The HTF cache depends on bar-time keys being unique and on the same frame feeding the same series. The trade-log identity check is the guard.
- Event counts are replay-only. Live has no persisted counts yet.
- Sandbox is Python 3.12; the project pins 3.13. Re-time on the target Python before quoting numbers.

## 9. Rev 2.1: gate funnel per strategy and refusal reasons (done)

- `seq/funnel.py`: `scope(name)` adds each count to the overall totals and to a per-scope child. Overall totals are unchanged, so `seq_select` and validation read the same numbers.
- `Bot.run_once`: each strategy's gate calls run in `scope("strategy|entry|symbol")`. Refusals count `refused:<reason>`, with numbers replaced by `#`.
- `e2e`: the report has `funnel` (overall and `by_scope`). It is collected for the whole replay, or reuses an outer collector.
- Measured on EURUSD, 3,000 bars: trade log identical to rev 2. The funnel per strategy shows MTF, HTF and LTF counts. Top refusal: "max open positions reached".
- `funnel` is excluded from the fixed-seed pin, like `event_counts`, `risk` and `r`.
- Tests: `tests/test_rev2_r_atr_counters.py` (4 new tests). Full suite: 2,352 passed, 4 skipped, plus the pin re-run above.


## 10. Rev 3: attribution of trades to MTF level, HTF OCL and LTF touch (done)

What it answers: at which MTF level, which HTF OCL and which LTF touch the trades were made, how each combination performed, and how many trades were stopped out at each HTF OCL, MTF level and LTF kind.

- **Order identity:** every order carries `attr` = {mtf: e.g. `aggressive_1`, htf: e.g. `conservative_2`, ltf: `aggressive` | `conservative`, leaf, ltf_ocl, tier}. It is read from the LTF touch decision's context (`seq/ladder_feed.attribution`).
- **Journal:** the open row stores `attr` (`ops/journal.record_open(attr=...)`). Live and replay use the same path. Orders placed before rev 3 have no attr and show as unattributed.
- **Summary:** `framework/attribution.py`, pure. Groups closed trades by MTF, HTF, LTF touch and the full combination. Reports trades, win %, net, profit factor (null plus `pf_inf` flag when there are no losses, so the JSON stays strict), average R, and reasons. Ranks combinations with at least `min_trades` (3) trades.
- **Stop-outs by level:** `stopouts` tables show, for each HTF OCL, MTF level and LTF kind, the count of SL stop-outs (framework HTF stop) and DISASTER stop-outs (broker stop), against the trades from that level.
- **Counters (funnel):** level counters per touch kind on the newest bar: `mtf_<stage>_ocl_<slot>`, `htf_<stage>_ocl_<slot>`, `ltf_aggressive`, `ltf_conservative`. The owner-pinned `htf_*_ocl_*` counter (`_count_ocl_ordinals`) is kept unchanged.
- **Where it is shown:** e2e report (`attribution`, `trade_attribution`, `funnel.substages`), `seq_select` (per strategy, aggregated across symbols and combos, in the saved results and on the console), and the live CLI `algolab attribution`.
- **Decided (owner, rev 3):** HTF conservative OCL has 2 slots only (`HTF_CONSERVATIVE_COUNT = 2`). No conservative slot 3 is counted or reported. HTF aggressive OCL has 3 slots.
- **Not done:** a dashboard panel for the attribution report.
- **Not yet verified:** live (no live journal here), and `seq_select` on real history (only synthetic data here, so the profit figures are not meaningful yet).

Defect found and fixed in this rev: a removed counter left a stale call. `Bot.run_once` caught the resulting exception and silently skipped every seq_ocl signal. Keep in mind: `Bot` logs strategy errors and continues, so a replay can look clean with zero trades. Check the log for "strategy ... failed".

Tests: `tests/test_rev2_r_atr_counters.py` (rev 2 and rev 3 cases), `tests/test_seq_funnel.py` (owner-pinned ordinals, unchanged). Last full run: 2,358 passed, 4 skipped.


## 11. Rev 3.1: audit follow-up (done)

- **FAIL kinds (`seq_engulfing_fail`, `seq_ocl_sell_fail_top`, `seq_ocl_sell_fail_bottom`):** the block is named `fail_kind_no_sell_path` and counted before any bar is read. The Bot skips the fetch when `needs_frames` is False. Each one fell from about 24 s to 6.4 s per 3,000-bar replay. `seq_select`'s default run skips them, and they stay selectable with `--strategies`.
- **Stage view for every strategy (`stages`):** bars → signals → not duplicate → filled, with refusals split by reason. Shown on the console.
- **Labels:** distinct events per gate versus bars by first failing gate are printed under separate headings.
- **Scan memo (rev 2 §6, item 1):** tried a digest-keyed memo. It was slower (0.102 s vs 0.037 s), so it was reverted. The memo is the original again. Not a speed-up, and not kept.
- **Tests:** four new tests cover the named block, the stage reconciliation, the memo's exactness and the default run. The pinned digest ignores the reporting-only `stages` key.
- **Checks:** trade log identical; full suite 2,363 passed, 4 skipped.


## 12. Rev 3.2: cycle scan costs (done, modest)

- `sequence._arrays` delegates to the cached `patterns._arrays` (same arrays).
- `_first_sweep_after_raw` scans HTF swings newest-first and stops at the first sweep (same answer: the largest matching index).
- Scan memo rejects a snapshot in O(1) when the newest bar differs (exact).
- `htf_swing_seen` returns at the first swing found.
- Result: e2e 3,000 bars 2m19s to 2m06s (about 9%). Trade log, stages and net identical. Full suite 2,363 passed, 4 skipped.
- Not done: the structural lever is incremental cycle state (plan rev 2 §6, items 1-2). It needs its own parity test before any change.
