import pytest


def test_personal_rules_are_reread_when_the_file_changes(tmp_path):
    import json
    from algolab.framework import personal as pe
    f = tmp_path / "risk.json"
    from algolab.profile import ROOT
    src = json.loads((ROOT / "config" / "risk.json").read_text())
    f.write_text(json.dumps(src))
    first = pe.load_personal(f)
    assert pe.load_personal(f) is first                          # unchanged file: served from the cache
    changed = {**src, "per_order_max_loss_pct": src["per_order_max_loss_pct"] + 0.1}
    f.write_text(json.dumps(changed, indent=3))                   # new size and mtime
    second = pe.load_personal(f)
    assert second.per_order_max_loss_pct == pytest.approx(src["per_order_max_loss_pct"] + 0.1)
    f.write_text("{ broken")
    with pytest.raises(pe.PersonalError):
        pe.load_personal(f)
