"""Audit A12: the replay's speed work must not change its results. A fixed-seed synthetic run is pinned to the
digest of the report produced before the speed work (the same run, seed 7, 1200 M5 bars). If this digest moves,
a speed change altered a trade, a price or a close reason: find out why before re-pinning."""
import hashlib
import json

from algolab.backtest.validate import SEQ_TYPES

# The pin is the BUY reference (Step 4): the five SELL types have their own tests and must not change this digest.
BUY_SEQ_TYPES = ("seq_engulfing", "seq_engulfing_fail", "seq_ocl", "seq_ocl_sell_fail_top", "seq_ocl_sell_fail_bottom")
from algolab.framework.e2e import run_e2e
from algolab.profile import ROOT

# Re-pinned 2026-12-12. Earlier changes that moved the output, each intended:
#   8ae01f0 (Dec 9): owner enabled seq_engulfing trial 9 and set its params (config).
#   e0abdd2 (Dec 10) and abde3b2 (Dec 11): Hilega-Milega gate on the seq_* entries (owner filter).
#   2026-12-12: fail-type setups (egpattern_body, ocl_top, ocl_bottom) no longer place BUY orders. The one
#   trade this seed used to take came from seq_engulfing_fail (a fail type) and was a wrong-side BUY.
# Re-pinned 2026-12-12 (owner rules). With the relaxed floor, one LTF OCL in the sample went live (1 order). The stop
# buffer is now the HTF ATR (owner): the wider stop makes that order's planned loss exceed the per-cycle loss ceiling,
# so it is refused (loss_ceiling). The sample places 0 orders. The strict floor also gives 0 orders.
# Re-pinned 2026-12-19: the fixture triple is now the owner-compliant M15/H1/M5 (mtf > htf > ltf). The previous digest
# (a5bb76b55a6d...) was for the non-compliant H1/M15/M5 triple, which the load-time check now refuses.
PINNED_DIGEST = "dc75d79728f9f6c1a108538208b299113fa30ecaa6876d5b77f0869f950a02cf" + ""


def test_fixed_seed_replay_output_is_unchanged():
    cfg = json.loads((ROOT / "config" / "framework.json").read_text())
    for s in cfg["strategies"]:
        s["params"]["htf"], s["params"]["mtf"], s["params"]["ltf"] = "M15", "H1", "M5"   # mtf > htf > ltf (2026-12-19)
    cfg["timeframe"] = "M5"
    # balance is pinned at 10000: the digest was taken at that balance, and the replay's default is now the
    # config's 100000. Changing the balance moves balance-dependent report fields, so this pin keeps the old one.
    rep = run_e2e(["EURUSD", "USDJPY"], bars=1200, seed=7, data_dir=None, prop_enabled=False,
                  strategy_types=BUY_SEQ_TYPES, framework_cfg=cfg, balance=10000.0)
    # Plan rev 2 added event counts, the gate funnel and per-trade planned risk / R. They are reporting only, so they are left out of
    # the pin: the digest still guards every decision (orders, fills, exits, P&L, checks).
    body = {k: v for k, v in rep.items() if k not in ("data", "event_counts", "funnel", "attribution",
                                                      "trade_attribution", "stages")}
    body["trade_log"] = [{k: v for k, v in t.items() if k not in ("risk", "r")} for t in body["trade_log"]]
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()
    assert rep["passed"]
    assert digest == PINNED_DIGEST, f"replay output changed: {rep['orders']} orders, net {rep['net']}"
