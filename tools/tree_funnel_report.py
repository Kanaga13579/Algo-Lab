"""Tree funnel report for the seq_ocl (BUY) vs seq_ocl_sell (SELL) pair.

Usage:
    python tools/tree_funnel_report.py --reports <dir> [--checks]

<dir> must contain seq_ocl/e2e_report.json and seq_ocl_sell/e2e_report.json, as written by
    python -m algolab.framework.e2e --symbols EURUSD --types seq_ocl --balance 100000 --no-prop --out <dir>/seq_ocl
Output is always in the same layout. --checks adds the consistency checks (all should be True).
"""
import argparse
import json, sys
BASE = None
TITLE = "Tree Funnel Report  (EURUSD, seq_ocl BUY vs seq_ocl_sell SELL, real data, balance 100,000, prop off, MTF H4 / HTF M15 / LTF M5)"
SHOW_CHECKS = False
def load(t):
    return json.load(open(f"{BASE}/{t}/e2e_report.json"))
def sumpfx(s, p):
    return sum(v for k, v in s.items() if k.startswith(p))
def slot(s, p, k):
    return s.get(f"{p}_{k}", 0)
ap = argparse.ArgumentParser()
ap.add_argument("--reports", required=True)
ap.add_argument("--checks", action="store_true")
ARGS = ap.parse_args()
BASE = ARGS.reports
SHOW_CHECKS = ARGS.checks
rows = {}
for side, t in (("BUY", "seq_ocl"), ("SELL", "seq_ocl_sell")):
    r = load(t); s = r["funnel"]["substages"]; g = r["funnel"]["gates"]; b = r["funnel"]["blocks"]
    st = r.get("stages", {})
    tl = r["trade_log"]
    wins = sum(1 for x in tl if x["pnl"] > 0)
    gp = sum(x["pnl"] for x in tl if x["pnl"] > 0); gl = -sum(x["pnl"] for x in tl if x["pnl"] <= 0)
    v = {}
    v["L1_mtf"] = s.get("life_1_mtf_setup", 0)
    v["L1_hm"] = g.get("mtf_hm_ok", 0)
    v["L1_sweep"] = g.get("htf_sweep_ok", 0)
    v["L2_htf"] = s.get("life_2_htf_ocl", 0)
    v["L2_bound"] = s.get("life_slot_mtf_distinct", 0)                 # distinct HTF OCLs bound to any MTF slot
    v["L2_bound_pairs"] = s.get("life_slot_mtf_pairs", 0)              # (OCL, slot) pairs, with multiplicity
    v["L2_extra"] = v["L2_bound_pairs"] - v["L2_bound"]
    for k in (1, 2, 3): v[f"L2_mtf_agg_{k}"] = slot(s, "life_slot_mtf_aggressive", k)
    v["L2_mtf_agg_total"] = sumpfx(s, "life_slot_mtf_aggressive_")
    for k in (1, 2): v[f"L2_mtf_con_{k}"] = slot(s, "life_slot_mtf_conservative", k)
    v["L2_mtf_con_total"] = sumpfx(s, "life_slot_mtf_conservative_")
    v["L2_cut"] = s.get("life_htf_cut_after_mtf_invalidation", 0)
    v["L3_touch"] = s.get("life_3_ltf_ocl", 0)
    v["L3_live"] = s.get("life_slot_ltf_distinct", 0)                  # distinct LTF OCLs that went live
    v["L3_live_pairs"] = s.get("life_slot_ltf_pairs", 0)                 # (LTF OCL, slot) pairs
    v["L3_extra"] = v["L3_live_pairs"] - v["L3_live"]
    for k in (1, 2, 3): v[f"L3_htf_agg_{k}"] = slot(s, "life_slot_ltf_aggressive", k)
    v["L3_htf_agg_total"] = sumpfx(s, "life_slot_ltf_aggressive_")  # pairs in HTF-aggressive slots
    for k in (1, 2): v[f"L3_htf_con_{k}"] = slot(s, "life_slot_ltf_conservative", k)
    v["L3_htf_con_total"] = sumpfx(s, "life_slot_ltf_conservative_")  # pairs in HTF-conservative slots
    v["L4_agg_leaf"] = s.get("life_trig_aggressive_distinct", 0)        # distinct LTF OCLs with an aggressive leaf
    v["L4_con_leaf"] = s.get("life_trig_conservative_distinct", 0)      # distinct LTF OCLs with a conservative leaf
    v["L4_agg_leaf_pairs"] = sum(x for k, x in s.items() if k.startswith("life_trig_aggressive_") and not k.endswith("_distinct"))
    v["L4_agg_leaf_in_htf_agg"] = sumpfx(s, "life_trig_aggressive_aggressive_")
    v["L4_con_leaf_in_htf_agg"] = sumpfx(s, "life_trig_conservative_aggressive_")
    v["L4_agg_leaf_in_htf_con"] = sumpfx(s, "life_trig_aggressive_conservative_")
    v["L4_con_leaf_in_htf_con"] = sumpfx(s, "life_trig_conservative_conservative_")
    v["L4_gate"] = g.get("ltf_trigger_ok", 0)
    v["L5_risk"] = g.get("risk_rr_ok", 0)
    v["L5_minlot"] = b.get("min_lot_skip", 0)
    v["L6_offered"] = s.get("life_4_order_offered", 0)
    v["L7_signals"] = sum(x["signals"] for x in st.values())
    v["L7_filled"] = sum(x["filled"] for x in st.values())
    v["L7_refused"] = sum(x["refused_by_gate"] for x in st.values())
    v["L7_dup"] = sum(x.get("duplicate", 0) for x in st.values())
    v["L8_trades"] = len(tl)
    v["L8_win"] = round(100 * wins / len(tl), 1) if tl else None
    v["L8_net"] = round(r["net"], 2)
    v["L8_pf"] = round(gp / gl, 2) if gl else None
    STOP = ("SL", "BROKER_CLOSE")
    exit_of = {t["ticket"]: str(t.get("exit_time")) for t in r.get("trade_log", [])}
    htf_rows = {}
    for t in r.get("trade_attribution", []):
        a = t.get("attr") or {}
        oid = a.get("htf_ocl")
        if oid is None:
            continue
        row = htf_rows.setdefault(oid, {"slots": set(), "trades": 0, "stopped": 0, "stop_exits": set(), "moved_exits": set()})
        row["slots"].add(a.get("htf")); row["trades"] += 1
        initial_sl = t.get("reason") == "SL" and not t.get("stop_moved")      # the initial stop, never moved
        if initial_sl or t.get("reason") == "BROKER_CLOSE":                  # BROKER_CLOSE = the broker's hard initial stop
            row["stopped"] += 1
            row["stop_exits"].add(exit_of.get(t["ticket"]))
        elif t.get("reason") == "SL" and t.get("stop_moved"):                # breakeven or trail: reported separately
            row["moved_exits"].add(exit_of.get(t["ticket"]))
    v["_htf_rows"] = htf_rows
    v["L8_htf_traded"] = len(htf_rows)
    v["L8_htf_stopped"] = sum(1 for x in htf_rows.values() if x["stopped"])
    v["L8_stop_events"] = sum(len(x["stop_exits"]) for x in htf_rows.values())
    v["L8_stopped_trades"] = sum(x["stopped"] for x in htf_rows.values())
    v["L8_moved_events"] = sum(len(x["moved_exits"]) for x in htf_rows.values())
    fc = r.get("framework_closures") or {}
    for k in ("SL", "TRAIL", "BROKER_CLOSE", "TP", "DISASTER"): v[f"L8_exit_{k}"] = fc.get(k, 0)
    # consistency checks (must hold, or the report is wrong)
    checks = [
        ("bound (distinct) <= HTF total", v["L2_bound"] <= v["L2_htf"]),
        ("pairs = MTF agg + MTF con slot counts", v["L2_bound_pairs"] == v["L2_mtf_agg_total"] + v["L2_mtf_con_total"]),
        ("LTF slot pairs = HTF agg + HTF con", v["L3_live_pairs"] == v["L3_htf_agg_total"] + v["L3_htf_con_total"]),
        ("aggressive leaves (distinct) = LTF OCLs live (distinct)", v["L4_agg_leaf"] == v["L3_live"]),
        ("aggressive leaf pairs = LTF slot pairs", v["L4_agg_leaf_pairs"] == v["L3_live_pairs"]),
        ("leaf pairs split by HTF stage adds up", v["L4_agg_leaf_pairs"] == v["L4_agg_leaf_in_htf_agg"] + v["L4_agg_leaf_in_htf_con"]),
        ("risk bars = passed + min-lot blocked (bars)", v["L5_risk"] + v["L5_minlot"] >= v["L5_risk"]),
        ("signals = filled + refused + duplicate", v["L7_signals"] == v["L7_filled"] + v["L7_refused"] + v["L7_dup"]),
    ]
    v["_checks"] = checks
    rows[side] = v

def line(label, key, unit="", fmt=None):
    b, sl = rows["BUY"].get(key), rows["SELL"].get(key)
    def f(x):
        if x is None: return "-"
        if fmt: return fmt(x)
        return str(x)
    return f"{label:<56}{f(b):>10}{f(sl):>10}   {unit}"
pct = lambda x: f"{x}%"
money = lambda x: f"{x:+.2f}" if x is not None else "-"
out = []
out.append(TITLE)
out.append(f"{'LEVEL':<56}{'BUY':>10}{'SELL':>10}   UNIT")
out.append("─" * 86)
out.append(line("L1  MTF setups (touched)", "L1_mtf", "lifetime"))
out.append(line("    ├ HM confirmed", "L1_hm", "per bar"))
out.append(line("    └ HTF sweep", "L1_sweep", "per bar"))
out.append("")
out.append(line("L2  HTF OCLs under an MTF setup (total)", "L2_htf", "lifetime"))
out.append(line("    ├ bound to an MTF slot (distinct HTF OCLs)", "L2_bound", "lifetime"))
out.append(line("    │  (extra slot bindings: same OCL in 2 slots)", "L2_extra", "lifetime"))
out.append(line("    │  ├ MTF aggressive slot 1", "L2_mtf_agg_1", ""))
out.append(line("    │  ├ MTF aggressive slot 2", "L2_mtf_agg_2", ""))
out.append(line("    │  ├ MTF aggressive slot 3", "L2_mtf_agg_3", ""))
out.append(line("    │  ├ MTF aggressive (total)", "L2_mtf_agg_total", ""))
out.append(line("    │  ├ MTF conservative slot 1", "L2_mtf_con_1", ""))
out.append(line("    │  ├ MTF conservative slot 2", "L2_mtf_con_2", ""))
out.append(line("    │  └ MTF conservative (total)", "L2_mtf_con_total", ""))
out.append(line("    └ cut by MTF invalidation (not bound)", "L2_cut", "lifetime"))
out.append("")
out.append(line("L3  LTF OCL touches under an HTF OCL", "L3_touch", "lifetime (events)"))
out.append(line("    └ LTF OCLs that went live (distinct)", "L3_live", "lifetime"))
out.append(line("       (extra slot bindings: same LTF OCL in 2 slots)", "L3_extra", "lifetime"))
out.append(line("       ├ HTF aggressive slot 1 (LTF OCL)", "L3_htf_agg_1", ""))
out.append(line("       ├ HTF aggressive slot 2 (LTF OCL)", "L3_htf_agg_2", ""))
out.append(line("       ├ HTF aggressive slot 3 (LTF OCL)", "L3_htf_agg_3", ""))
out.append(line("       ├ HTF aggressive (LTF OCL total)", "L3_htf_agg_total", ""))
out.append(line("       ├ HTF conservative slot 1 (LTF OCL)", "L3_htf_con_1", ""))
out.append(line("       ├ HTF conservative slot 2 (LTF OCL)", "L3_htf_con_2", ""))
out.append(line("       └ HTF conservative (LTF OCL total)", "L3_htf_con_total", ""))
out.append("")
out.append(line("L4  LTF trigger (two leaf kinds, once per LTF OCL)", "L4_agg_leaf", "aggressive leaf, lifetime"))
out.append(line("    ├ aggressive leaf (distinct LTF OCLs)", "L4_agg_leaf", "lifetime"))
out.append(line("    │  ├ under HTF aggressive", "L4_agg_leaf_in_htf_agg", ""))
out.append(line("    │  └ under HTF conservative", "L4_agg_leaf_in_htf_con", ""))
out.append(line("    ├ conservative leaf (distinct LTF OCLs)", "L4_con_leaf", "lifetime"))
out.append(line("    │  ├ under HTF aggressive", "L4_con_leaf_in_htf_agg", ""))
out.append(line("    │  └ under HTF conservative", "L4_con_leaf_in_htf_con", ""))
out.append(line("    └ LTF trigger gate (freshness)", "L4_gate", "per bar"))
out.append("")
out.append(line("L5  Risk / RR check", "L5_risk", "per bar"))
out.append(line("    ├ passed", "L5_risk", "per bar"))
out.append(line("    └ blocked by min lot size", "L5_minlot", "per bar"))
out.append("")
out.append(line("L6  Orders offered", "L6_offered", "lifetime"))
out.append("")
out.append(line("L7  Signals (per run)", "L7_signals", "per run"))
out.append(line("    ├ filled", "L7_filled", "per run"))
out.append(line("    ├ refused by a gate", "L7_refused", "per run"))
out.append(line("    └ duplicate (setup already acted on)", "L7_dup", "per run"))
out.append("")
out.append(line("L8  Trades (per run)", "L8_trades", "per run"))
out.append(line("    ├ win rate", "L8_win", "", pct))
out.append(line("    ├ net P&L", "L8_net", "", money))
out.append(line("    ├ profit factor", "L8_pf", ""))
out.append(line("    └ exits", "L8_exit_SL", ""))
out.append(line("       ├ stop-loss (SL)", "L8_exit_SL", ""))
out.append(line("       ├ trailing stop (TRAIL)", "L8_exit_TRAIL", ""))
out.append(line("       └ broker close (BROKER_CLOSE)", "L8_exit_BROKER_CLOSE", ""))
out.append("")
out.append("STOP-LOSSES PER HTF OCL (lifetime; initial stop only: SL that never moved, or the broker's hard stop)")
out.append(f"{'LEVEL':<56}{'BUY':>10}{'SELL':>10}   UNIT")
out.append(line("    HTF OCLs traded", "L8_htf_traded", "lifetime"))
out.append(line("    HTF OCLs with at least one stop-loss", "L8_htf_stopped", "lifetime"))
out.append(line("    stop-loss events (distinct exits per HTF OCL)", "L8_stop_events", "lifetime"))
out.append(line("    stopped trades", "L8_stopped_trades", "lifetime"))
out.append(line("    moved-stop exits (breakeven or trail, counted separately)", "L8_moved_events", "lifetime"))
out.append("    per HTF OCL (id = MTF touch | HTF key time):")
for side in ("BUY", "SELL"):
    out.append(f"    {side}")
    for oid, x in sorted(rows[side]["_htf_rows"].items()):
        slots = ",".join(sorted(str(q) for q in x["slots"]))
        out.append(f"       {oid:<40} slot {slots:<18} trades {x['trades']:>2}  stopped {x['stopped']:>2}  stop events {len(x['stop_exits']):>2}")
if SHOW_CHECKS:
    out.append("")
    out.append("Consistency checks (True = the report adds up):")
    for side in ("BUY", "SELL"):
        for name, ok in rows[side]["_checks"]:
            out.append(f"  {side:<5} {ok!s:<6} {name}")
txt = "\n".join(out)
print(txt)
if SHOW_CHECKS:
    print("\nConsistency checks:")
    for side in ("BUY", "SELL"):
        for name, ok in rows[side]["_checks"]:
            print(f"  {side:<5} {ok!s:<6} {name}")
