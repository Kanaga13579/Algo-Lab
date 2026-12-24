"""The validation gate must replay enabled framework items even while the top-level "enabled" switch is false.

Catch-22 this guards against: the switch stays off until validation passes, and the gate used to select nothing
while the switch was off, so it could never pass. Entries are selected by their own flags (entry_only), and the
switch is still fingerprinted, so turning it on later makes the report stale.

These tests use a symbol with no data, so the replay stops at the data check and never simulates trades.
"""
import json

from algolab.backtest import validate

NO_DATA_SYMBOL = "ZZZNODATA"


def _framework(tmp_path, top_enabled: bool):
    cfg = tmp_path / "framework.json"
    cfg.write_text(json.dumps({
        "enabled": top_enabled,
        "timeframe": "M1",
        "symbols": [{"symbol": NO_DATA_SYMBOL, "enabled": True}],
        "strategies": [{"type": "seq_engulfing", "enabled": True,
                        "params": {"htf": "M5", "mtf": "M15", "ltf": "M1"}}],
    }))
    return cfg


def test_top_level_off_selects_nothing_without_entry_only(tmp_path, monkeypatch):
    monkeypatch.setattr(validate, "FRAMEWORK_CONFIG", _framework(tmp_path, top_enabled=False))
    res = validate.framework_replay({"framework_replay_bars": 10}, symbols=[NO_DATA_SYMBOL])
    assert res["passed"] is False
    assert any("no framework strategies enabled" in r for r in res["reasons"])


def test_entry_only_replays_enabled_items_with_top_level_off(tmp_path, monkeypatch):
    monkeypatch.setattr(validate, "FRAMEWORK_CONFIG", _framework(tmp_path, top_enabled=False))
    res = validate.framework_replay({"framework_replay_bars": 10}, symbols=[NO_DATA_SYMBOL], entry_only=True)
    assert res["types"] == ["seq_engulfing"]
    assert not any("no framework strategies enabled" in r for r in res["reasons"])
    assert any("data missing" in r for r in res["reasons"])   # it got as far as the data check, and failed closed


def test_run_validation_uses_entry_flags_and_fails_closed_without_data(tmp_path, monkeypatch):
    monkeypatch.setattr(validate, "FRAMEWORK_CONFIG", _framework(tmp_path, top_enabled=False))
    report = tmp_path / "validation.json"
    monkeypatch.setattr(validate, "REPORT", report)
    res = validate.run_validation()
    assert res["passed"] is False                              # no data, so no pass
    assert not any("no framework strategies enabled" in r for r in res["reasons"])
    assert any("data missing" in r for r in res["reasons"])
    assert json.loads(report.read_text())["framework"]["types"] == ["seq_engulfing"]
