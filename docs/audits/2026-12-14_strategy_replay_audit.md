# Strategy replay audit: time, funnel and filters (2026-12-14)

Scope: every registered strategy type replayed through `run_e2e` on the **live configured triple and timeframe**
(`config/framework.json`: LTF M1, MTF M15, HTF M5), synthetic EURUSD, 3,000 M5-units seed 7, prop off.
Raw numbers: `strategy_replay_audit_2026-12-14.json`. Runner: `run_strategy_audit.py`.

**Data caveat:** synthetic random walk. The profit figures here say nothing about edge. Use them for cost and wiring only.

## 1. Time per strategy (wall, single process, this sandbox)

| Strategy | Wall s | Share | Orders | Trades |
|---|---:|---:|---:|---:|
| seq_ocl | 95.7 | 41.7 % | 18 | 18 |
| seq_engulfing | 56.3 | 24.6 % | 10 | 10 |
| seq_engulfing_fail | 23.6 | 10.3 % | 0 | 0 |
| seq_ocl_sell_fail_top | 24.4 | 10.6 % | 0 | 0 |
| seq_ocl_sell_fail_bottom | 24.5 | 10.7 % | 0 | 0 |
| plain_template | 3.5 | 1.5 % | 30 | 30 |
| breakout_example | 1.3 | 0.6 % | 0 | 0 |
| discovered | not run | - | - | - |

- **31.6 % of all replay time (72.5 s) goes to the three FAIL-type kinds.** They can never place an order. `ladder_feed`/`sequence.FAIL_KINDS` returns an empty list before any gate runs, so the funnel records nothing for them.
- `discovered` needs a genome from `reports/discovery.json`. No such report is in the repo, so it was not audited.

## 2. Where the time goes (cProfile, 1,000 bars)

**seq_ocl (66 s profiled):** `seq/cycle.run` is 31.9 s cumulative (48 %). Inside it:
- `_first_sweep_after_raw`: 6.8 s, 8,087 calls
- `patterns.swing_pattern`: 5.9 s, 760,188 calls
- pandas overhead on top: `frame.__getitem__` 11.0 s, `__finalize__`, `to_numpy`, `array_equal`, and per-element datetime boxing (`_box_func`).

**seq_ocl_sell_fail_top (14.7 s profiled, does nothing):** `replay.candles` is 7.4 s (50 %). Three timeframes are fetched and copied every bar, then the strategy returns empty. `run_framework` is 14.4 s in total.

Two conclusions:
1. The seq_ocl cost is in the cycle scans and pandas column access, not in the broker.
2. Dead strategies still pay the full candle-fetch cost every bar.

## 3. Where signals are filtered

The `blocks` counter records the **first gate a bar fails**, so each bar is counted once. These counts partition the bars and can be compared.

**seq_engulfing (14,870 bars):** HM not confirmed 43.0 %, no HTF sweep 27.4 %, no MTF setup 16.0 %, no LTF trigger 13.5 %.

**seq_ocl (14,870 bars):** HM not confirmed 50.9 %, no LTF trigger 38.5 %, no HTF sweep 10.4 %.

So the **Hilega-Milega confirmation on the MTF** is the largest bar filter for both active seq strategies. For seq_ocl, the **LTF trigger** is the second.

The gate events (`mtf_setup_ok → htf_sweep_ok → …`) are **distinct events** (one per setup, sweep or order), not bars. They are not on the same scale as the blocks, so I do not rank filters from them. For seq_ocl the event counts are MTF setups 77, HM ok 72, HTF sweep 20, LTF trigger 19, orders 22.

**plain_template:** 300 signals, 30 executed. 257 refused by the **expectancy gate** and 4 by the entry gate. That gate is the filter: about 86 % of its signals are stopped before entry. It has no funnel, so only these event counts exist.

**breakout_example:** 870 bars, no signals in this sample. Nothing to say about its filters.

## 4. Findings and recommended next steps (not implemented)

1. **Skip the three FAIL kinds** in `seq_select` and in default replays until a SELL path is built and validated. They cost 31.6 % of replay time and add no information. Also skip their candle fetch: have the strategy declare it needs no frames, so `Bot` does not fetch them.
2. **Give every strategy a funnel.** Plain strategies currently report only event counts. The expectancy-gate refusal (257 of 300) should be visible per strategy in the same report.
3. **Make dead kinds visible.** Record a block reason when a FAIL kind returns early, so the funnel is not silent.
4. **Speed up seq_ocl's cycle scans**: the frame-content memo and the pandas column access inside `cycle.run` (see plan rev 2, §6).
5. **Keep bar blocks and event counts separate** in reports. Mixing them made the funnel look like a chain when it is not one.

## 5. Not done in this audit

- Real history (CSV) runs: none in this sandbox.
- `discovered`: needs a discovery genome.
- Live replay of the expectancy gate on real trades.

## 6. Follow-up: the three FAIL kinds, and what was implemented

**Where the FAIL kinds block.** `seq_engulfing_fail` (kind `egpattern_body`), `seq_ocl_sell_fail_top` (`ocl_top`) and
`seq_ocl_sell_fail_bottom` (`ocl_bottom`) are all in `sequence.FAIL_KINDS`. The block was in `SeqStrategy._ladder_signals`,
its first line: `if self.kind in FAIL_KINDS: return []`. It recorded nothing, and the Bot had already fetched three timeframes
of bars for it. So every bar stopped silently, after paying for the fetch.

**Now:** the block is named `fail_kind_no_sell_path`. It is counted in `signal_frames` before any bar is read, so all 14,870
bars show under that one reason. The Bot does not fetch bars for a strategy whose `needs_frames` is False, and no order is possible
without a SELL path.

Measured (EURUSD, 3,000 bars, live config):

| Strategy | Before | After |
|---|---:|---:|
| seq_ocl_sell_fail_top | 24.4 s | 6.4 s |
| seq_engulfing_fail | 23.6 s | 6.3 s |

The remaining 6.4 s is per-bar framework overhead (the cycle still runs `run_framework` on every bar). Removing that means
not registering the strategy in the replay at all, which is a config decision.

**Other recommendations implemented**
- `seq_select` default run now skips the three FAIL kinds. They stay selectable with `--strategies`. The output says which were skipped.
- Every strategy now has a stage view in the e2e report (`stages`): bars → signals → not duplicate → filled, with refusals split by reason.
  Plain strategies get the same view from their Bot counters, so they have a funnel too.
- The console labels counts by unit: "distinct events per gate" versus "bars by first failing gate". Bar counts can overlap when
  catch-up orders are placed on a bar that was also blocked.

**Recommendation 4 (speed up the seq_ocl cycle scans): tried, not kept.** A digest-keyed scan memo was built and checked
for identical results. It was slower than the original (0.102 s against 0.037 s on the same frames), because hashing the full window on every
call costs more than the early-exit comparison it replaced. The original memo is restored. Real saving still needs a different
approach: the pandas column access inside `cycle.run` (`frame.__getitem__`, `to_numpy`, datetime boxing) is the largest share of the cost.

**Checks:** trade log identical to the previous run (21 of 21 trades); full suite 2,363 passed, 4 skipped.

## 7. Next step done: cycle scan costs (rev 3.2)

Profile of a 1,000-bar seq_ocl replay (cProfile overstates small functions, so wall clock is the judge):

- `cycle.run` is about 40% of the profiled time. `replay.candles` is about 15%.
- Inside `cycle.run`: the frame-content memo (`_results_for`) cost 5.5 s over 70,560 lookups. Each lookup compared full arrays against up to 32 snapshots.
- `htf_swing_seen` cost 2.7 s, only to count funnel events.
- `sequence._arrays` converted whole frames 121,693 times (5.1 s profiled). It had no cache.

Changes, each exact:
1. `sequence._arrays` delegates to the identity-checked cache in `patterns`. Same arrays.
2. `_first_sweep_after_raw` reads HTF swings newest-first and stops at the first with a sweep. The old loop overwrote its answer with each later match, so the largest index wins either way.
3. `_results_for` rejects a snapshot in O(1) when the newest bar differs, before any full comparison. Equal frames have equal newest bars, so no match is missed.
4. `htf_swing_seen` returns at the first swing found (boolean answer).

Measured, EURUSD 3,000 bars, full e2e: 2m19s to 2m06s (about 9%). Trade log, stage counts and net identical (21 trades, net -20.14). A micro-benchmark on 1,000 bars showed no measurable gain (26.97 s before and after).

Not done: the real structural cost is that `cycle.run` runs on every LTF bar (2,435 calls for 1,000 bars, about 9 ms each profiled), and the LTF loop (`ltf_loop`) runs per bar. The big lever is an incremental cycle state, which is plan rev 2 §6 items 1-2. That is a larger change and needs its own parity test.
