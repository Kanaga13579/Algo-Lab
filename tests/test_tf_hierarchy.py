"""Owner timeframe hierarchy enforced at load time (2026-12-19): mtf > htf > ltf, compared in seconds, fails closed."""
import json
from pathlib import Path

import pytest

from algolab.framework import e2e
from algolab.framework import tf_hierarchy as T

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("htf,mtf,ltf", [("M15", "H4", "M5"), ("M5", "M15", "M1"), ("H1", "H4", "M15"), ("M5", "M30", "M1")])
def test_valid_triples_pass(htf, mtf, ltf):
    T.check_triple(htf, mtf, ltf)


@pytest.mark.parametrize("htf,mtf,ltf", [("H4", "H1", "M15"),     # the old seq_ocl triple
                                         ("M15", "M15", "M5"),     # equal is not greater
                                         ("M5", "M15", "M15"),
                                         ("M15", "H4", "M30"),     # ltf is longer than htf
                                         ("h4", "h1", "m15")])     # case-insensitive names still violate the rule
def test_invalid_triples_fail_closed(htf, mtf, ltf):
    with pytest.raises(T.TimeframeHierarchyError):
        T.check_triple(htf, mtf, ltf)


def test_unknown_timeframe_name_raises_value_error():
    with pytest.raises(ValueError):
        T.check_triple("H7", "H4", "M5")


def test_the_real_config_passes_every_entry():
    T.check_config(json.loads((ROOT / "config" / "framework.json").read_text()))


def test_check_config_names_the_entry_that_breaks_the_rule():
    cfg = {"strategies": [{"type": "good", "params": {"htf": "M15", "mtf": "H4", "ltf": "M5"}},
                          {"type": "bad_one", "params": {"htf": "H4", "mtf": "H1", "ltf": "M15"}}]}
    with pytest.raises(T.TimeframeHierarchyError) as err:
        T.check_config(cfg)
    assert "strategies[1]" in str(err.value) and "bad_one" in str(err.value)


def test_entries_without_a_triple_are_not_checked():
    T.check_config({"strategies": [{"type": "plain", "params": {}}, {"type": "no_params"}]})


def test_replay_refuses_an_invalid_triple_before_reading_bars():
    cfg = json.loads((ROOT / "config" / "framework.json").read_text())
    for s in cfg["strategies"]:
        if s["type"] == "seq_ocl":
            s["params"].update({"htf": "H4", "mtf": "H1", "ltf": "M15"})
    with pytest.raises(T.TimeframeHierarchyError):
        e2e.run_e2e(["EURUSD"], bars=200, seed=1, data_dir=None, prop_enabled=False,
                    strategy_types=("seq_ocl",), framework_cfg=cfg)
