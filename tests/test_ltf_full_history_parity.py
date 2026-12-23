"""Full-history parity for the LTF cycle (2026-12-19). The incremental run, fed with the strategy's own frames (1,500 bars,
the config count of seq_ocl and seq_ocl_sell), must agree with a reference built once from the start of the dataset on
every call of the 19 Oct to 23 Oct 2026 window (1,009 calls, 20 Oct 00:00 to 23 Oct 12:00). Stable identifiers only:
the MTF touch time and the HTF key time for a cycle, the LTF OCL id and touch time for an event. Cycles born before the
incremental run starts are outside its universe and are excluded from both sides."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from algolab.backtest.engine import load_csv
from algolab.framework.strategies.seq import cycle as C

DATA = Path(__file__).resolve().parent.parent / "data"
FRAME = 1500                                  # the config count of seq_ocl / seq_ocl_sell
WIN_LO, WIN_HI = pd.Timestamp("2026-10-20 00:00"), pd.Timestamp("2026-10-23 12:00")
INC_FROM = pd.Timestamp("2026-10-19 00:00")


def _stable(c):
    p = str(c.htf_id).split("|")
    return (p[1], p[-1])


def _events(ev, keep_cycle):
    out = {}
    if ev is None:
        return out
    for c in ev.cycles:
        cid = _stable(c)
        if not keep_cycle(cid):
            continue
        for e in c.events:
            if e[0] in ("aggressive", "conservative"):
                out.setdefault(cid, set()).add((e[0], str(e[1]), pd.Timestamp(e[3])))
    return out


@pytest.mark.parametrize("kind", ["ocl_key", "ocl_key_sell"])
def test_incremental_run_with_full_frames_matches_full_history_on_every_call(kind):
    if not (DATA / "EURUSD_M5.csv").exists():
        pytest.skip("EURUSD data not in data/")
    H4 = load_csv(DATA / "EURUSD_H4.csv"); M15 = load_csv(DATA / "EURUSD_M15.csv"); M5 = load_csv(DATA / "EURUSD_M5.csv")
    # reference: one run from the start of the dataset to the end of the window, no window limit
    C.clear_scan_memo(); C.clear_ltf_runs(forget_disk=True)
    full = C.run(kind, H4[H4.index <= WIN_HI], M15[M15.index <= WIN_HI], M5[M5.index <= WIN_HI])
    full_by_cycle = {}
    for c in (full.cycles if full is not None else []):
        for e in c.events:
            if e[0] in ("aggressive", "conservative"):
                full_by_cycle.setdefault(_stable(c), []).append((e[0], str(e[1]), pd.Timestamp(e[3])))
    C.clear_scan_memo(); C.clear_ltf_runs(forget_disk=True)
    calls = 0
    for end in M5[(M5.index >= INC_FROM) & (M5.index <= WIN_HI)].index:
        ltf = M5[M5.index <= end].iloc[-FRAME:]
        htf = M15[M15.index <= end].iloc[-FRAME:]
        mtf = H4[H4.index <= end].iloc[-FRAME:]
        ev = C.run(kind, mtf, htf, ltf)
        if end < WIN_LO:
            continue
        calls += 1
        inc = _events(ev, lambda cid: pd.Timestamp(cid[1]) >= INC_FROM)
        exp = {}
        for cid, evs in full_by_cycle.items():
            if pd.Timestamp(cid[1]) < INC_FROM:
                continue
            keep = {x for x in evs if x[2] <= end}
            if keep:
                exp[cid] = keep
        assert inc == exp, f"{kind} disagrees with the full-history reference at {end}"
    assert calls == 1009
