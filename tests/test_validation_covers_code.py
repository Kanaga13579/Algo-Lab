"""Audit 2026-12-12: the validation fingerprint must change when trading code changes, not only config."""
from algolab.backtest import validate as v


def _tree(root, files: dict[str, str]):
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


def test_code_change_in_framework_changes_fingerprint(tmp_path, monkeypatch):
    _tree(tmp_path, {"src/algolab/framework/strat.py": "X = 1\n", "src/algolab/backtest/bt.py": "Y = 1\n"})
    monkeypatch.setattr(v, "ROOT", tmp_path)
    before = v.code_fingerprint()
    (tmp_path / "src/algolab/framework/strat.py").write_text("X = 2\n")
    assert v.code_fingerprint() != before


def test_code_change_in_backtest_changes_fingerprint(tmp_path, monkeypatch):
    _tree(tmp_path, {"src/algolab/framework/strat.py": "X = 1\n", "src/algolab/backtest/bt.py": "Y = 1\n"})
    monkeypatch.setattr(v, "ROOT", tmp_path)
    before = v.code_fingerprint()
    (tmp_path / "src/algolab/backtest/bt.py").write_text("Y = 2\n")
    assert v.code_fingerprint() != before


def test_file_outside_trading_packages_does_not_change_fingerprint(tmp_path, monkeypatch):
    _tree(tmp_path, {"src/algolab/framework/strat.py": "X = 1\n", "src/algolab/dashboard/ui.py": "Z = 1\n"})
    monkeypatch.setattr(v, "ROOT", tmp_path)
    before = v.code_fingerprint()
    (tmp_path / "src/algolab/dashboard/ui.py").write_text("Z = 2\n")
    assert v.code_fingerprint() == before
