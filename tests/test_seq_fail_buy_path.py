"""BUY path for the three fail-kind strategies (owner, 2026-12-15).

seq_engulfing_fail (egpattern_body), seq_ocl_sell_fail_top (ocl_top) and seq_ocl_sell_fail_bottom (ocl_bottom) are
BUY setups. They use the same funnel as seq_engulfing and seq_ocl: MTF setup -> Hilega-Milega -> HTF sweep and HTF
OCL -> LTF trigger -> stop and sizing. No SELL order is built for any kind.

Fixtures are hand-made bars (seq_fixtures.py plus the HTF and LTF rows below). Expected values are computed by hand in
the comments. The owner's rules for the fail kinds are not yet confirmed (plan step 1): these tests pin the rules as the
code has them now.

Timeline note: the MTF fixture runs 00:00 to 02:45, the HTF OCL key is touched at 07:00, and the LTF trigger bars are
shifted to 07:00 onward so the trigger comes after the HTF key touch, as the cycle engine requires.
"""
import pandas as pd
import pytest

from algolab.framework.strategies.ladder.book import LotSpec
from algolab.framework.strategies.seq import ladder_feed as LF
from seq_fixtures import C1, C2, C3, GREEN_B, RED_A, frame, ltf_frame, mtf_frame

SPEC = LotSpec(contract_size=100_000, lot_step=0.01, min_lot=0.01, max_lots=50.0, rate=1.0)
FAIL_CASES = [("egpattern_body", "seq_engulfing_fail"),
              ("ocl_top", "seq_ocl_sell_fail_top"),
              ("ocl_bottom", "seq_ocl_sell_fail_bottom")]

# ---- hand-computed values for these fixtures ----
ENTRY = 1.0960                 # LTF key level the trigger touches (KIND_CASES in seq_fixtures.py)
OCL_LOWS = (1.0940, 1.0890, 1.0895)   # lows of C1, C2, C3 (the HTF OCL bars)
HTF_LOW = min(OCL_LOWS)        # 1.0890: the HTF low the stop is built from
SL_MULT, BROKER_MULT = 0.5, 1.0
ATR_HTF = 0.0040               # HTF ATR given to the stop
BROKER_LEVEL = HTF_LOW - (SL_MULT + BROKER_MULT) * ATR_HTF   # 1.0890 - 1.5 * 0.0040 = 1.0830
STOP_DISTANCE = ENTRY - BROKER_LEVEL                         # 1.0960 - 1.0830 = 0.0130


def htf_buy_frame():
    """Four base bars (sweep of the swing low at 1.0880, then the HTF OCL C1-C2-C3 at bars 4-6), then the key touch
    at bar 7 (low 1.0940 <= key 1.0950 <= high 1.0970 is the HTF key of C2 open, touched at 07:00)."""
    rows = [RED_A, GREEN_B, (1.0930, 1.0940, 1.0850, 1.0880), (1.0880, 1.0900, 1.0870, 1.0890),
            C1, C2, C3, (1.0960, 1.0970, 1.0940, 1.0955)]
    return frame(rows, [60 * k for k in range(len(rows))])


def ltf_buy_frame(stale=False):
    """The seq_fixtures LTF bars, moved to start at 07:00 (after the HTF key touch).
    stale=True: the key (1.0960) is touched on bar 28 (09:20), and the newest closed bar 29 (09:25) closes at 1.1005
    without touching it. That is an older touch, which only catch-up can still use."""
    df = ltf_frame(stale=False)
    if stale:
        df.iloc[28] = (1.0985, 1.1000, 1.0950, 1.0995)      # low 1.0950 touches the key 1.0960
        df.iloc[29] = (1.0995, 1.1010, 1.0990, 1.1005)      # newest close 1.1005, no touch of the key
    df.index = df.index + pd.Timedelta(minutes=420)
    return df


def orders_for(kind, mtf, htf, ltf, *, catch_up_bars=1, catch_up_max_atr=0.5, atr_ltf=0.0020, atr_htf=ATR_HTF,
               equity=100_000, allocation_pct=10.0):
    return LF.newest_orders(
        kind, mtf, htf, ltf, equity=equity, spec=SPEC, allocation_pct=allocation_pct, buffer_room=0.01,
        atr_by_time={t: atr_ltf for t in ltf.index}, atr_mult=1.0,
        htf_atr_by_time={t: atr_htf for t in htf.index},
        sl_atr_mult=SL_MULT, broker_atr_mult=BROKER_MULT,
        target_rr=2.0, trail_enabled=True,
        catch_up_bars=catch_up_bars, catch_up_max_atr=catch_up_max_atr)


# ---- valid BUY trigger ----

@pytest.mark.parametrize("kind,strategy", FAIL_CASES)
def test_valid_buy_trigger_places_a_buy_at_the_level_with_the_hand_computed_stop(kind, strategy):
    orders = orders_for(kind, mtf_frame(kind), htf_buy_frame(), ltf_buy_frame())
    assert len(orders) == 1, f"{strategy}: one valid trigger on the newest bar must place one BUY"
    o = orders[0]
    assert o.price == pytest.approx(ENTRY)
    assert o.stop == pytest.approx(STOP_DISTANCE)            # 0.0130: entry 1.0960 minus broker level 1.0830
    assert o.stop > 0                                        # a BUY stop sits below its entry
    assert SPEC.min_lot <= o.lots <= SPEC.max_lots
    assert o.risk_fraction <= 0.004 + 1e-12                  # per-order cap


@pytest.mark.parametrize("kind,strategy", FAIL_CASES)
def test_no_pattern_means_no_order(kind, strategy):
    flat = frame([(1.1100, 1.1120, 1.1090, 1.1110)] * 12, [15 * k for k in range(12)])
    assert orders_for(kind, flat, htf_buy_frame(), ltf_buy_frame()) == [], strategy


# ---- expired catch_up_bars ----

def test_engulfing_fail_stale_touch_is_offered_only_inside_the_catch_up_window():
    stale = ltf_buy_frame(stale=True)        # touch on bar 28 (09:20); newest closed bar 29 (09:25) closes at 1.1005
    mtf = mtf_frame("egpattern_body")
    # catch_up_bars=1: only the newest bar counts, so the 09:20 touch has expired
    assert orders_for("egpattern_body", mtf, htf_buy_frame(), stale, catch_up_bars=1, atr_ltf=0.0100) == []
    # catch_up_bars=3, ATR 0.0100: newest close 1.1005 <= 1.0960 + 0.5 x 0.0100 = 1.1010, so offered
    got = orders_for("egpattern_body", mtf, htf_buy_frame(), stale, catch_up_bars=3, atr_ltf=0.0100)
    assert len(got) == 1 and got[0].price == pytest.approx(ENTRY)
    assert got[0].stop == pytest.approx(STOP_DISTANCE)


@pytest.mark.parametrize("kind,strategy", FAIL_CASES)
def test_expired_catch_up_places_nothing_for_each_fail_kind(kind, strategy):
    stale = ltf_buy_frame(stale=True)
    assert orders_for(kind, mtf_frame(kind), htf_buy_frame(), stale, catch_up_bars=1, atr_ltf=0.0100) == [], strategy


# ---- invalidations ----

@pytest.mark.parametrize("kind,strategy", FAIL_CASES)
def test_catch_up_refused_when_price_has_run_past_reach(kind, strategy):
    """A late touch is invalid once the newest close is above entry + catch_up_max_atr x ATR.
    newest close 1.1005 > 1.0960 + 0.5 x 0.0020 = 1.0970, so the move has gone."""
    stale = ltf_buy_frame(stale=True)
    assert orders_for(kind, mtf_frame(kind), htf_buy_frame(), stale, catch_up_bars=3, atr_ltf=0.0020) == [], strategy


@pytest.mark.parametrize("kind,strategy", FAIL_CASES)
def test_no_atr_for_the_stop_fails_closed(kind, strategy):
    assert orders_for(kind, mtf_frame(kind), htf_buy_frame(), ltf_buy_frame(),
                      atr_htf=float("nan")) == [], strategy


@pytest.mark.parametrize("kind,strategy", FAIL_CASES)
def test_unconfirmed_pattern_is_invalidated_and_places_nothing(kind, strategy):
    """Rewrite the MTF confirm candle (row 6) so it closes below the pattern's level: the setup is not confirmed."""
    base = mtf_frame(kind)
    rows = [tuple(base.iloc[i][["open", "high", "low", "close"]]) for i in range(12)]
    rows[6] = (1.0990, 1.1000, 1.0950, 1.0960)
    m = frame(rows, [15 * k for k in range(12)])
    assert orders_for(kind, m, htf_buy_frame(), ltf_buy_frame()) == [], strategy


@pytest.mark.parametrize("kind,strategy", FAIL_CASES)
def test_every_fail_kind_order_is_a_buy_with_a_stop_below_entry(kind, strategy):
    for o in orders_for(kind, mtf_frame(kind), htf_buy_frame(), ltf_buy_frame()):
        assert o.stop < o.price, f"{strategy}: a BUY stop sits below its entry"
