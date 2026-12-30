"""Only validated strategies may enter the framework (owner decision, Opal Lab v3).

Enabling goes through scope.enable_strategy, which needs a current passing per-item record. This file checks:
  - the framework and every strategy are disabled in config until they pass validation;
  - a strategy with no record cannot be enabled (fail closed).
"""
import json
from pathlib import Path

from algolab.framework import scope

ROOT = Path(__file__).resolve().parents[1]


def test_framework_and_all_strategies_are_disabled_until_validated():
    fw = json.loads((ROOT / "config" / "framework.json").read_text(encoding="utf-8"))
    assert fw["enabled"] is False
    assert [e["type"] for e in fw["strategies"] if e.get("enabled") is True] == []


def test_enable_is_refused_without_a_validation_record(tmp_path):
    ok, why = scope.check_enable(tmp_path, "strategy:seq_engulfing", "any-fingerprint")
    assert ok is False
    assert "no validation record" in why
