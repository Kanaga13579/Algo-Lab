"""SELL dispatch parity (plan rev 2, Step 4): every SELL setup kind on frame F equals its BUY counterpart on the
reflected frame R(F) (x -> K - x, high and low swapped), with each level reflected. Covers the MTF candidates and
their conservative levels, the reference chain evaluate() (touch, HTF sweep, LTF pattern, trigger) and the fail confirms.
"""
import random
from pathlib import Path

import pandas as pd
import pytest

from algolab.framework.strategies.seq import sequence as Q

K = 3.0
PAIRS = [("egpattern_open", "egpattern_open_sell"), ("egpattern_body", "egpattern_body_sell"),
         ("ocl_key", "ocl_key_sell"), ("ocl_top", "ocl_top_sell"), ("ocl_bottom", "ocl_bottom_sell")]


def _frame(seed: int, n: int, freq: str, amp: float = 0.0012, big: bool = True) -> pd.DataFrame:
    rng = random.Random(seed)
    rows, px = [], 1.10
    for _ in range(n):
        o = px
        body = rng.choice([-1, 1]) * rng.uniform(0.5, 1.0) * amp if big else rng.uniform(-amp, amp)
        c = o + body
        wick = rng.uniform(0.00001, 0.0002) if big else rng.uniform(0.0002, 0.0008)
        rows.append((o, max(o, c) + wick, min(o, c) - wick, c))
        px = c
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"],
                        index=pd.date_range("2026-01-01", periods=n, freq=freq))


def _reflect(df: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({"open": K - df["open"], "high": K - df["low"], "low": K - df["high"],
                         "close": K - df["close"]}, index=df.index)


@pytest.mark.parametrize("buy_kind,sell_kind", PAIRS)
def test_all_setups_mirror_with_reflected_levels(buy_kind, sell_kind):
    hits = 0
    for seed in range(40):
        f = _frame(seed, 60, "15min")
        r = _reflect(f)
        s = list(Q.all_setups(f, sell_kind))
        b = list(Q.all_setups(r, buy_kind))
        assert [e for e, _ in s] == [e for e, _ in b], (seed, buy_kind)
        for (_, ls), (_, lb) in zip(s, b):
            assert ls == pytest.approx(K - lb, abs=1e-12), (seed, buy_kind)
        # the scalar reference agrees with the vectorised masks
        assert list(Q.all_setups_scalar(f, sell_kind)) == s
        hits += len(s)
    assert hits > 0, buy_kind


@pytest.mark.parametrize("buy_kind,sell_kind", PAIRS)
def test_conservative_levels_mirror(buy_kind, sell_kind):
    checked = 0
    for seed in range(40):
        f = _frame(seed, 60, "15min")
        r = _reflect(f)
        for end, _ in Q.all_setups(r, buy_kind):
            cb = Q.mtf_conservative(r, buy_kind, end)
            cs = Q.mtf_conservative(f, sell_kind, end)
            if cb is None:
                assert cs is None
            else:
                assert cs == pytest.approx(K - cb, abs=1e-12), (seed, end)
                checked += 1
    assert checked > 0, buy_kind


REAL = Path(__file__).resolve().parent.parent / "data"


def _real(name):
    from algolab.backtest.engine import load_csv
    path = REAL / name
    if not path.exists():
        pytest.skip(f"{name} not in data/")
    return load_csv(path)


@pytest.mark.parametrize("buy_kind,sell_kind", PAIRS)
def test_evaluate_chain_mirrors_buy_on_real_eurusd_windows(buy_kind, sell_kind):
    """Real history (data/EURUSD_*.csv): windows of 60 M15 bars, the H1 bars closed by then, and the M1 bars of the same
    span. Every window: SELL on the real bars equals BUY on the reflected bars, with each level reflected. The windows
    also show how often each kind reaches an entry, so the test is known not to be vacuous."""
    m15, h1, m1 = _real("EURUSD_M15.csv"), _real("EURUSD_H1.csv"), _real("EURUSD_M1.csv")
    entries = 0
    for i in range(0, len(m15) - 60, 10):
        mtf = m15.iloc[i:i + 60]
        end = mtf.index[-1]
        htf = h1[h1.index <= end].iloc[-40:]
        ltf = m1[(m1.index > mtf.index[0]) & (m1.index <= end)].iloc[-200:]
        if len(htf) < 4 or len(ltf) < 4:
            continue
        s = Q.evaluate(sell_kind, mtf, htf, ltf)
        b = Q.evaluate(buy_kind, _reflect(mtf), _reflect(htf), _reflect(ltf))
        assert (s is None) == (b is None), (i, buy_kind)
        if s is None:
            continue
        entries += 1
        for key in ("pattern_time", "touch_time", "sweep_time", "ocl_time", "trigger_time"):
            assert s[key] == b[key], (i, key)
        for key in ("entry", "level", "conservative", "htf_low"):
            if b[key] is None:
                assert s[key] is None
            else:
                assert s[key] == pytest.approx(K - b[key], abs=1e-12), (i, key)
    globals().setdefault("_ENTRIES", {})[sell_kind] = entries


def test_real_windows_reach_entries_for_most_sell_kinds():
    counts = globals().get("_ENTRIES", {})
    if not counts:
        pytest.skip("run the real-data parity tests first")
    assert sum(1 for v in counts.values() if v > 0) >= 3, counts


def test_unknown_kind_fails_closed():
    with pytest.raises(ValueError):
        Q.side_of("not_a_kind")
