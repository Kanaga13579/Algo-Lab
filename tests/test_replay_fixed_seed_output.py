"""Audit A12: the replay's speed work must not change its results. A fixed-seed synthetic run is pinned to the
digest of the report produced before the speed work (the same run, seed 7, 1200 M5 bars). If this digest moves,
a speed change altered a trade, a price or a close reason: find out why before re-pinning."""
import hashlib
import json

from algolab.backtest.validate import SEQ_TYPES
from algolab.framework.e2e import run_e2e
from algolab.profile import ROOT

# Re-pinned 2026-12-12. Earlier changes that moved the output, each intended:
#   8ae01f0 (Dec 9): owner enabled seq_engulfing trial 9 and set its params (config).
#   e0abdd2 (Dec 10) and abde3b2 (Dec 11): Hilega-Milega gate on the seq_* entries (owner filter).
#   2026-12-12: fail-type setups (egpattern_body, ocl_top, ocl_bottom) no longer place BUY orders. The one
#   trade this seed used to take came from seq_engulfing_fail (a fail type) and was a wrong-side BUY.
# Re-pinned 2026-12-12 (owner rules): the new OCL validity (valid above the floor when the formation closes above it)
# lets one LTF OCL in the sample go live: 1 order, net -11.05. The strict floor gives 0 orders.
PINNED_DIGEST = "63e117210e895f51fe253353a0835e0fb9539840638f7fe4223f7871d8921717" + ""


def test_fixed_seed_replay_output_is_unchanged():
    cfg = json.loads((ROOT / "config" / "framework.json").read_text())
    for s in cfg["strategies"]:
        s["params"]["htf"], s["params"]["mtf"], s["params"]["ltf"] = "H1", "M15", "M5"
    cfg["timeframe"] = "M5"
    rep = run_e2e(["EURUSD", "USDJPY"], bars=1200, seed=7, data_dir=None, prop_enabled=False,
                  strategy_types=tuple(SEQ_TYPES), framework_cfg=cfg)
    body = {k: v for k, v in rep.items() if k != "data"}
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()
    assert rep["passed"]
    assert digest == PINNED_DIGEST, f"replay output changed: {rep['orders']} orders, net {rep['net']}"
