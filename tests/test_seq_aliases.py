"""Phase 4: guide names resolve to the canonical strategies. Canonical names are unchanged (config, validation, journal)."""
import pytest

from algolab.framework.strategies import registry as R
from algolab.framework.strategies.seq import strategies as S

PAIRS = [
    ("seq_buy_engulf", "seq_engulfing"),
    ("seq_engulf_fail_to_buy", "seq_engulfing_fail"),
    ("seq_buy_ocl", "seq_ocl"),
    ("seq_sell_ocl_fail_to_buy_top", "seq_ocl_sell_fail_top"),
    ("seq_sell_ocl_fail_to_buy_bottom", "seq_ocl_sell_fail_bottom"),
]


@pytest.mark.parametrize("alias,canonical", PAIRS)
def test_alias_loads_the_canonical_strategy(alias, canonical):
    assert R.load(alias) is R.load(canonical)
    assert R.load(alias).name == canonical


@pytest.mark.parametrize("alias,canonical", PAIRS)
def test_canonical_name_is_unchanged(alias, canonical):
    assert R.canonical(canonical) == canonical
    assert R.canonical(alias) == canonical


def test_unknown_name_still_fails_closed():
    with pytest.raises(KeyError):
        R.load("seq_not_a_strategy")


def test_every_seq_strategy_has_a_display_name():
    names = {c.name for c in S.STRATEGY}
    assert names == set(S.DISPLAY_NAMES)


def test_config_uses_only_canonical_names():
    # Several code paths compare config "type" strings directly (e2e, seq_select, framework_runner). An alias in the
    # config would not match them and would be skipped silently, so config keeps the canonical names until migration.
    import json
    from pathlib import Path
    fw = json.loads((Path(__file__).resolve().parents[1] / "config" / "framework.json").read_text())
    used = {e["type"] for e in fw["strategies"]}
    assert not (used & set(R.ALIASES)), used & set(R.ALIASES)
