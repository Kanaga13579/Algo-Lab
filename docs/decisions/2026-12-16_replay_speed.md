# 2026-12-16: where the replay's run cost goes (five seq strategies, simulated data)

Measured with `scripts/replay_profile.py` (2,000 M5 bars, EURUSD, seed 7, the five seq_* strategies, prop on).
Wall clock: 50 s before, 46 to 50 s after. Figures are inclusive: a row contains the rows indented under it.

| Stage | Share of wall time | Notes |
|---|---|---|
| Strategy signal, all five (per bar) | 54 % | 39,480 calls |
| Scan: `cycle.run` per setup kind | 30 % | rescans the 300-bar window every bar |
| Scan: LTF loop | 10 % | |
| Scan: HTF sweep | 4 % | 112,680 calls |
| Scan: HTF OCL stage | 2 % | |
| Scan: MTF conservative touch | 2 % | |
| ATR (incremental) | 3 % | |
| State writes (per bar) | 11 % | 39,526 atomic writes, four per bar |
| build_bot (rebuilds strategies per bar) | 5 % | |
| Other work in `run_once` (gates, sizer, fills, prop) | about 20 % | the rest of `run_once` |

## Why it is slow

1. The scan rebuilds every setup from the full 300-bar window once per bar, for each strategy kind. Nothing from the
   previous bar is reused, because each new bar changes the window's content.
2. The scan memo compared each frame against up to 32 snapshots with array comparisons. Each call cost more than the
   scan it saved.
3. Every bar writes four state files with fsync and a `.bak` copy, and the strategies are rebuilt from those files.

## What was changed (output unchanged)

- `cycle._results_for`: the snapshot memo is keyed by the exact bytes of the arrays and the index. Equal bytes give
  equal results, so the hit is exact. A lookup is O(1) instead of up to 32 array comparisons.
- `ops/state.py`: inside `skip_unchanged_writes` (the replay only), writes skip fsync and the `.bak` copy. Live code
  never sets the flag.
- Checked: the replay report is identical to the baseline (excluding timing fields); the seq, replay, e2e and
  full test suites pass.

Result: about 15 % less wall time (63 s to 54 s in one run, 50 s in a second).

## Not changed, and why

- Incremental scanning (reusing last bar's setups instead of rescanning the window). This is the biggest remaining
  cost, but it changes how setups are found, so it needs its own parity proof against the current trade log.
- Keeping strategy objects alive between bars instead of rebuilding them. This changes how state is restored, so it
  needs a parity check too.
- The per-bar prop state write. The state changes on almost every bar, so it cannot be skipped without changing
  what is persisted.

## Next step (needs approval)

Incremental scanning for `cycle.run`, with a parity test that the trade log stays byte-identical on the fixed-seed
replays. Expected saving: most of the 30 % scan share.

## Incremental scan: the touch memo (done)

`cycle._setup_record` keeps, per setup, a copy of the bars its answer depends on: from `end - 8` up to the newest bar
it has checked. Setup key = (kind, level). On the next bar the copy is compared with the current bars. If they match,
only the bars added since are scanned: the first cover of the level (while untouched), then the first close below the
pattern low (while open). Keys are the bars themselves, not timestamps, so symbols or replays with the same timestamps
cannot share an entry. Entries are bounded (4 per key, 4096 keys).

- Fixed-start kinds (`egpattern_open`, `ocl_key`) also keep the "not touched yet" state.
- Sell-fail kinds (`egpattern_body`, `ocl_top`, `ocl_bottom`) keep only touched setups: their confirm can still move the
  start while it is pending.
- The plain scan is kept as `_scan` / `_setup_record_raw`, and `_TOUCH_MEMO_ON` switches the memo off.

Checked: `tests/test_touch_memo_parity.py` compares memo on and off over every sliding window for all five kinds, and
requires the memo to answer at least half of the setup evaluations without a scan. The replay report is identical to
the baseline. Measured (2,000 bars): touch memo 0.3 s of 45 s, down from about 14 s in the scan before this change.

## What is left (measured, not changed)

| Stage | Seconds (of about 45 s) | Share | Why it is still there |
|---|---|---|---|
| Pattern detection, `all_setups` | 5.2 | 11 % | Each bar checks every candidate end with Python predicates |
| LTF loop | 4.1 | 9 % | Scans the LTF bars for every HTF OCL cycle |
| HTF sweep | 0.5 | 1 % | |
| State writes | 4.7 | 10 % | Four files per bar |
| Rebuilding strategies | 2.3 | 5 % | |

Next candidates: vectorise the pattern predicates per frame (must match the scalar rules bit for bit, checked on random
bars), and an incremental LTF loop. Both need their own parity test before they can be used.

## HTF sweep switch per strategy (owner, 2026-12-16)

- `SeqStrategy` takes `htf_sweep_gate` (default true, real bool only). When off, `cycle.run(sweep_on=False)` starts the
  HTF OCL search at the MTF touch, the same rule the ocl_bottom kind already uses. Assumption to confirm: "sweep off"
  means exactly that (no swing sweep, no sweep void).
- `config/framework.json`: each seq_* entry has `"htf_sweep_gate": true`.
- Trade setup: a second On/Off block, saved, audited as `htf_sweep_gate:<strategy>`, and marks validation stale.

## Vectorised pattern detection (exact, not a measured end-to-end gain)

`sequence._candidates` computes each pattern rule as a boolean mask over the frame. `all_setups` returns the same list
as `all_setups_scalar` (the scalar reference, kept). `tests/test_seq_vector_patterns.py` checks exact equality on random
walks, integer-grid bars (ties, zero ranges) and every fixture shape: 106 cases, 0 mismatches, and the frames really
produce setups for every kind.

Per call on a 300-bar frame: about 25 to 55 microseconds vectorised, against 130 to 390 microseconds for the full scalar
list. The replay's end-to-end gain is small and was not visible above the sandbox's timing noise (the same build
measured 31 s and 39 s of CPU time on repeat runs). The replay report is identical to the baseline.


## LTF loop (done, with two open correctness gaps)

The LTF loop was already incremental: `_ltf_run` resumes a kept run from its last bar, after checking that the bars
match. The measured cost was not the loop itself. Of the 5.2 s spent in `_ltf_run` (1,000 bars), 2.8 s went to a pandas
`index.get_indexer` call on every resume. It is now one binary search on the integer timestamps. Same answer for a
sorted, unique index (`tests/test_ltf_loop_incremental.py::test_position_lookup_matches_get_indexer`). The replay report
is identical to the baseline.

Checked on growing history (every bar kept, one bar per call): kept run equals a fresh run on all 4,400 steps, 0
mismatches.

Open gaps found by the parity tests (recorded as expected failures, not changed):

1. Sliding window: the kept run holds history older than the 300-bar window. A fresh run on the window (after a restart)
   can give different events and different state. Fix options: keep the window longer, or persist the run.
2. Several bars per call (a skipped cycle): the answer can differ from bar-by-bar, because the pending fail-pattern delay
   is set from the frame length at the time. Fix option: store the pending confirm as a bar index, not a delay.

Both need an owner decision because they change trade timing rules. Until then, a skipped cycle or a restart can change
the LTF events.

## LTF gaps fixed (owner decision, 2026-12-16)

Gap 2 (several bars per call): a sell-fail LTF candidate no longer stores a frame-length delay. `ltf_patterns(...,
confirm_scan=False)` returns the candidate pending. The loop then reads the confirm bar by bar: the first close above
the confirm level must be a green candle with a body over 50 % (then it may touch from the next bar), or it voids the
candidate. The answer depends only on bars already processed.

Gap 1 (restart): each kept run is saved to `state/ltf_run_<sha256 of key>.json` after every call (not in the replay, whose
state folder is private and never restarted). After a restart the run is loaded only if the frame continues it: the
last bar read must be in the frame, and every bar up to it must match by time and price. Otherwise, or if the file is
unreadable or malformed, the run is rebuilt from the frame and a log line says why. The bar history kept is capped at
1024 bars.

Behaviour change, stated plainly: the old per-call rule could let a sell-fail LTF candidate touch two bars after it formed
before its confirm (the delay was measured against the frame's end). The new rule waits for the confirm. On the replay
used here the report is unchanged, so no trade moved; on other data a trade may now be skipped that the old rule took.

Tests (`tests/test_ltf_loop_incremental.py`, now strict parity tests):
- continuous run equals a from-scratch batch run on every bar (two symbols and htf levels),
- restart (memory dropped, disk kept) equals the continuous run on every 300-bar sliding window,
- a call every 5th bar equals a from-scratch run on the same frame,
- a persisted run whose bars changed is discarded and rebuilt,
- a corrupt persisted file is discarded and rebuilt,
- the run is written under `state/`.

## Optimizer review (2026-12-16)

Bugs fixed (`optimize/autotune.py`):
1. `run_trades` defaulted to no start, so trades that open in a window's warm-up bars were kept in the search path and
   used to score and to fit the ML model. It now drops them, using the window's own start by default. Test:
   `tests/test_autotune_window_bugs.py`. Note: the live config's search window starts at the first bar, so no warm-up
   bars exist there and the live config was not affected. The bug matters for any window that starts mid-history.
2. `run_autotune` and `run_sealed_test` loaded the history before refusing unpinned window dates. The refusal now comes
   first, after the config checks and before any data is read. Test: the same file.

Not done, and why:
- No parameters were tuned. `data/` has no CSV files, `window_dates` is unset, `strategy_type` is unset, and the search
  space holds only `ml_threshold`. Tuning on synthetic data would produce numbers with no meaning, and the rules say
  no strategy or optimisation is adopted without out-of-sample evidence.
- Owner decisions needed before any tuning: which strategy parameters to search, the calendar window dates, and real
  history for the symbols.

## Stop rule: HTF close only (owner, 2026-12-17)

- The position stop is the HTF low. It is invalidated only when a closed HTF candle closes below it. An M1 (LTF)
  close, or a wick, no longer exits a group. The check runs once per HTF bar (last_stop_bar).
- The LTF low never stops a position. It only cancels the LTF pattern (the loop's own invalidation).
- Groups saved before the rule (no htf field) keep the old M1 close rule.
- Not changed, to be decided by the owner: the broker disaster stop (HTF low minus 0.5 ATR minus 1.0 ATR, filled on a
  tick through it) still exits intrabar. The conservative trail still uses M1 closes.
- Replay, seq_engulfing, real data: same trade counts; net EURUSD 3.26 to 3.56, GBPUSD 65.12 to 65.07, USDJPY 5.56 to
  5.56, AUDUSD 5.14 to 5.86.
