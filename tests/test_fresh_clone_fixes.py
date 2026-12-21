"""Regression tests for the 2026-12-16 fixes (docs/decisions/2026-12-16_fresh_clone_no_trades.md)."""
import json
import re

from algolab.backtest import validate
from algolab.ops import journal
from algolab.profile import ROOT


def _config_interval() -> int:
    return int(json.loads((ROOT / "config" / "framework.json").read_text())["cycle_interval_minutes"])


def test_systemd_service_interval_matches_config():
    text = (ROOT / "deploy" / "systemd" / "algolab-framework.service").read_text()
    declared = re.findall(r"^Environment=ALGOLAB_CYCLE_MINUTES=(\d+)$", text, re.M)
    assert declared == [str(_config_interval())]


def test_systemd_timer_runs_every_config_interval():
    text = (ROOT / "deploy" / "systemd" / "algolab-framework.timer").read_text()
    spec = re.search(r"^OnCalendar=(.+)$", text, re.M).group(1)
    assert spec.strip() == "*-*-* *:*:30"          # every minute, 30 s after the bar: matches the M1 config
    assert _config_interval() == 1


def test_framework_is_off_until_validated():
    fw = json.loads((ROOT / "config" / "framework.json").read_text())
    assert fw["enabled"] is False


def test_seq_engulfing_entry_trades_every_enabled_symbol():
    fw = json.loads((ROOT / "config" / "framework.json").read_text())
    entry = next(e for e in fw["strategies"] if e["type"] == "seq_engulfing")
    assert entry.get("symbol") is None      # no per-entry symbol restriction; the top-level symbols list decides


def test_journal_cache_sees_appends_and_returns_copies(tmp_path, monkeypatch):
    monkeypatch.setattr(journal, "STATE_DIR", tmp_path)
    journal._CACHE.update(key=None, rows=[])
    assert journal.read() == []
    journal.record_open(source="framework", strategy="s", symbol="GBPUSD", side="BUY", ticket=1,
                        lots=0.1, entry=1.0, sl=0.9, tp=None)
    rows = journal.read()
    assert [r["kind"] for r in rows] == ["open"]
    rows.append({"kind": "tampered"})                  # a caller's list is a copy
    assert [r["kind"] for r in journal.read()] == ["open"]
    journal.record_close({"strategy": "s", "symbol": "GBPUSD", "reason": "SL", "price": 0.9,
                          "ticket": 1, "pnl": -5.0})
    assert [r["kind"] for r in journal.read()] == ["open", "close"]


def test_journal_cache_follows_an_external_write(tmp_path, monkeypatch):
    monkeypatch.setattr(journal, "STATE_DIR", tmp_path)
    journal._CACHE.update(key=None, rows=[])
    journal.record_open(source="framework", strategy="s", symbol="GBPUSD", side="BUY", ticket=1,
                        lots=0.1, entry=1.0, sl=0.9, tp=None)
    assert len(journal.read()) == 1
    with (tmp_path / journal.FILE).open("a", encoding="utf-8") as fh:   # written by another process
        fh.write('{"kind": "close", "ticket": 1, "pnl": 2.0, "strategy": "s", "symbol": "GBPUSD"}\n')
    assert [r["kind"] for r in journal.read()] == ["open", "close"]


def test_code_fingerprint_detects_a_same_size_edit_with_the_same_mtime(tmp_path, monkeypatch):
    import os
    base = tmp_path / "src" / "algolab"
    for sub in validate.CODE_DIRS:
        (base / sub).mkdir(parents=True)
        (base / sub / "mod.py").write_text("x = 1\n")
    monkeypatch.setattr(validate, "ROOT", tmp_path)
    first = validate.code_fingerprint()
    assert validate.code_fingerprint() == first        # unchanged files: same digest
    target = base / validate.CODE_DIRS[0] / "mod.py"
    st = target.stat()
    target.write_text("x = 2\n")                       # same size ...
    os.utime(target, ns=(st.st_atime_ns, st.st_mtime_ns))   # ... and same mtime, as a coarse timestamp tick gives
    assert validate.code_fingerprint() != first
