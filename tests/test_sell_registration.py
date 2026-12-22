"""Step 4: the five SELL-only types are registered beside the five BUY types, disabled in config, and fail closed until
the SELL cycle is mirrored. The memo keys carry the side (L2, L3)."""
import json
from pathlib import Path

import pytest

from algolab.framework.strategies.seq import cycle as C
from algolab.framework.strategies.seq import patterns as P
from algolab.framework.strategies.seq import sequence as Q
from algolab.framework.strategies.seq import strategies as S

ROOT = Path(__file__).resolve().parent.parent
BUY_TYPES = ["seq_engulfing", "seq_engulfing_fail", "seq_ocl", "seq_ocl_sell_fail_top", "seq_ocl_sell_fail_bottom"]
SELL_TYPES = {"seq_engulfing_sell": "egpattern_open_sell", "seq_ocl_sell": "ocl_key_sell",
              "seq_engulfing_fail_sell": "egpattern_body_sell", "seq_ocl_buy_fail_top": "ocl_top_sell",
              "seq_ocl_buy_fail_bottom": "ocl_bottom_sell"}


def test_ten_types_registered_with_the_expected_kinds():
    by_name = {cls.name: cls for cls in S.STRATEGY}
    assert set(BUY_TYPES) <= set(by_name)
    for name, kind in SELL_TYPES.items():
        assert name in by_name and by_name[name].kind == kind
        assert Q.side_of(kind) == "SELL"
    for name in BUY_TYPES:
        assert Q.side_of(by_name[name].kind) == "BUY"


PAIRS = {"seq_engulfing": "seq_engulfing_sell", "seq_ocl": "seq_ocl_sell",
         "seq_engulfing_fail": "seq_engulfing_fail_sell", "seq_ocl_sell_fail_top": "seq_ocl_buy_fail_top",
         "seq_ocl_sell_fail_bottom": "seq_ocl_buy_fail_bottom"}


OWNER_ENABLED_SELL = set()          # 2026-12-19: all five SELL types stay disabled until validated on the compliant triple


def test_sell_types_are_disabled_and_mirror_their_buy_entries():
    cfg = json.loads((ROOT / "config" / "framework.json").read_text())
    for buy, sell in PAIRS.items():
        buy_rows = [e for e in cfg["strategies"] if e["type"] == buy]
        sell_rows = [e for e in cfg["strategies"] if e["type"] == sell]
        assert sell_rows, f"{sell} is missing from config/framework.json"
        assert all(e["enabled"] is (sell in OWNER_ENABLED_SELL) for e in sell_rows)
        assert len(sell_rows) == len(buy_rows)
        assert sorted(str(e.get("symbol")) for e in sell_rows) == sorted(str(e.get("symbol")) for e in buy_rows)


def test_sell_strategy_no_longer_blocks_on_the_cycle():
    """Step 4b: the SELL cycle and order path are mirrored, so a SELL kind reaches the cycle (no named block)."""
    from algolab.framework.strategies.seq import funnel as FF
    from tests.test_sell_sequence_parity import _frame
    st = S.SeqOclSell("EURUSD", htf="H1", mtf="M15", ltf="M5")
    mtf, htf, ltf = _frame(3, 60, "15min"), _frame(4, 40, "1h", amp=0.004), _frame(5, 200, "1min", amp=0.0004)
    with FF.collect() as fc:
        assert st.signal_frames({"H1": htf, "M15": mtf, "M5": ltf}) is None     # no ladder context: fail closed
    assert "sell_cycle_not_mirrored" not in fc.as_dict()["blocks"]


def test_cycle_run_accepts_a_sell_kind_and_refuses_unknown_kinds():
    import pandas as pd
    empty = pd.DataFrame(columns=["open", "high", "low", "close"], index=pd.DatetimeIndex([]))
    assert C.run("ocl_key_sell", empty, empty, empty) is None       # too short: nothing live, no error
    with pytest.raises(ValueError):
        C.run("not_a_kind", empty, empty, empty)
