"""Audit 2026-12-12: the loop pause and the Windows task interval come from config/framework.json, not a fixed 5."""
import json
from pathlib import Path

from algolab.live import pipeline

ROOT = Path(__file__).resolve().parents[1]


def test_loop_pause_equals_configured_cycle_interval(monkeypatch):
    monkeypatch.setattr(pipeline, "load_config", lambda: {"cycle_interval_minutes": 1})
    assert pipeline.default_pause_seconds() == 60.0


def test_loop_pause_falls_back_to_300_when_config_unreadable(monkeypatch):
    def boom():
        raise OSError("no config")
    monkeypatch.setattr(pipeline, "load_config", boom)
    assert pipeline.default_pause_seconds() == float(pipeline.DEFAULT_PAUSE_SECONDS)


def test_loop_pause_matches_the_committed_config():
    cfg = json.loads((ROOT / "config" / "framework.json").read_text())
    assert pipeline.default_pause_seconds() == float(cfg["cycle_interval_minutes"]) * 60.0


def test_windows_task_reads_interval_from_config_not_a_fixed_five():
    text = (ROOT / "deploy" / "windows" / "register_framework_task.ps1").read_text()
    assert "[int]$Minutes = 0" in text
    assert "config\\framework.json" in text
    assert "[int]$Minutes = 5" not in text
