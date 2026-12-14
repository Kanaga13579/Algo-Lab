import json, logging, time, sys
from pathlib import Path
sys.path.insert(0, "/home/claude/Algo-Lab/src")
from algolab.framework import e2e
from algolab.backtest.validate import SEQ_TYPES
root = Path("/home/claude/Algo-Lab")
base = json.loads((root / "config" / "framework.json").read_text())
class Count(logging.Handler):
    def __init__(self): super().__init__(); self.errors = []
    def emit(self, rec):
        if "failed" in rec.getMessage() and rec.levelno >= logging.ERROR: self.errors.append(rec.getMessage()[:200])
h = Count(); logging.getLogger().addHandler(h); logging.getLogger().setLevel(logging.ERROR)
TYPES = [t for t in SEQ_TYPES] + ["breakout_example", "plain_template"]
out = {}
for t in TYPES:
    if t in SEQ_TYPES:
        live = next(e for e in base["strategies"] if e["type"] == t)
        entry = {"type": t, "enabled": True, "params": dict(live["params"])}
        tf = base["timeframe"]
    else:
        entry = {"type": t, "enabled": True, "params": {}}
        tf = "M15"
    cfg = {**base, "enabled": True, "strategies": [entry], "timeframe": tf}
    h.errors.clear()
    t0 = time.perf_counter()
    try:
        rep = e2e.run_e2e(["EURUSD"], bars=3000, seed=7, data_dir=None, prop_enabled=False,
                          strategy_types=(t,), framework_cfg=cfg)
        wall = round(time.perf_counter() - t0, 1)
        out[t] = {"wall_s": wall, "orders": rep["orders"], "trades": rep["trades"], "net": rep["net"],
                  "passed": rep["passed"], "event_counts": rep["event_counts"], "funnel": rep["funnel"],
                  "attribution_trades": rep["attribution"]["attributed"], "errors": list(h.errors[:3]),
                  "error_count": len(h.errors)}
    except Exception as e:
        out[t] = {"wall_s": round(time.perf_counter() - t0, 1), "exception": f"{type(e).__name__}: {e}"[:300]}
    print(t, json.dumps({k: v for k, v in out[t].items() if k not in ("funnel", "event_counts")}, default=str), flush=True)
    json.dump(out, open("/home/claude/audit/audit_live.json", "w"), default=str, indent=1)
print("DONE", flush=True)
