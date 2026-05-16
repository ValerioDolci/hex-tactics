"""Summary 'umano' per Valerio: top winning, balance issues, lite-stack problem."""
import json
from collections import defaultdict

with open("/tmp/overnight_balance_results.json") as f:
    data = json.load(f)

valid = [m for m in data["matchups"] if m["avg_steps"] >= 30]
suspect = [m for m in data["matchups"] if m["avg_steps"] < 30]

print(f"=== STAGE 5b BALANCE TEST — 223 matchup totali ({len(valid)} validi, {len(suspect)} sospetti) ===\n")

# 1) Lite-stack è un disastro?
lite_stack_results = [m for m in valid if "lite_stack" in m["team_a_label"] or "lite_stack" in m["team_b_label"]]
lite_stack_ties = [m for m in lite_stack_results if m["tr"] >= 0.8]
print(f"## 1. LITE_STACK problem")
print(f"   Lite_stack involved: {len(lite_stack_results)} match validi")
print(f"   Di cui ≥80% TIE: {len(lite_stack_ties)} ({len(lite_stack_ties)/max(1,len(lite_stack_results))*100:.0f}%)")
print(f"   Avg WR del lato lite_stack quando A: ", end="")
lite_a_wr = [m["wr"] for m in lite_stack_results if "lite_stack" in m["team_a_label"]]
print(f"{sum(lite_a_wr)/max(1,len(lite_a_wr)):.0%} (n={len(lite_a_wr)})")
print(f"   → CONCLUSIONE: lite_stack di 5+ unit STALLA. Composizione no-armor + 0 skill non chiude i match.\n")

# 2) Mirror per tier (a parità budget) — chi vince?
print(f"## 2. MIRROR DENTRO STESSO BUDGET (chi è vincente a parità di costo)")
mirror_dict = defaultdict(lambda: {"wins": [], "labels": set()})
for m in valid:
    if m["team_a_label"] == m["team_b_label"]:  # mirror
        # Skip — mirror ha WR=0.5 by definition (modello = entrambi i lati)
        continue
    if abs(m["cost_a"] - m["cost_b"]) / max(m["cost_a"], m["cost_b"]) < 0.05:  # iso-cost
        # Identifica "tier A" e "tier B"
        tier_a = "lite" if "lite_stack" in m["team_a_label"] else (
            "elite" if "elite" in m["team_a_label"] else (
            "high" if "high" in m["team_a_label"] else "med"))
        tier_b = "lite" if "lite_stack" in m["team_b_label"] else (
            "elite" if "elite" in m["team_b_label"] else (
            "high" if "high" in m["team_b_label"] else "med"))
        if tier_a != tier_b:
            key = f"{tier_a} vs {tier_b}"
            mirror_dict[key]["wins"].append(m["wr"])
            mirror_dict[key]["labels"].add((m["arch"], m["budget"]))
for k in sorted(mirror_dict.keys()):
    wrs = mirror_dict[k]["wins"]
    print(f"   {k:<22} avg WR(A) = {sum(wrs)/len(wrs):.0%}  (n={len(wrs)})")

# 3) Top 10 cleanest balanced match (WR 30-70%, low TIE)
print(f"\n## 3. TOP 10 MATCHUP BILANCIATI (WR 30-70%, TIE<40%) — il modello gioca davvero")
balanced = [m for m in valid if 0.30 <= m["wr"] <= 0.70 and m["tr"] < 0.40]
balanced.sort(key=lambda m: -m["avg_steps"])
for m in balanced[:10]:
    la = m['team_a_label'][:30]
    lb = m['team_b_label'][:30]
    print(f"   [{m['arch']:>10} b={m['budget']}] {la:<30} vs {lb:<30}  WR={m['wr']*100:>4.0f}%  T={m['tr']*100:>4.0f}%  steps={m['avg_steps']:>4.0f}")

# 4) Top 10 SQUILIBRATI (un lato domina ≥85%)
print(f"\n## 4. TOP 10 SQUILIBRATI (un lato vince ≥85%)")
unbalanced = [m for m in valid if (m["wr"] >= 0.85 or m["lr"] >= 0.85) and m["tr"] < 0.30]
unbalanced.sort(key=lambda m: -max(m["wr"], m["lr"]))
for m in unbalanced[:10]:
    la = m['team_a_label'][:30]
    lb = m['team_b_label'][:30]
    print(f"   [{m['arch']:>10} b={m['budget']}] {la:<30} vs {lb:<30}  WR={m['wr']*100:>4.0f}%  L={m['lr']*100:>4.0f}%  T={m['tr']*100:>4.0f}%")

# 5) Ranking archetipi: quale archetipo è più "vincente" in questa scala costo?
print(f"\n## 5. ARCHETIPO RANKING (frazione di match con WR≥0.5 e TIE<50%, escl mirror)")
arch_stats = defaultdict(lambda: {"play": 0, "win": 0})
for m in valid:
    if m["arch"] in ["mixed", "cross"]: continue
    if m["team_a_label"] == m["team_b_label"]: continue  # skip mirror
    if m["tr"] >= 0.50: continue
    arch_stats[m["arch"]]["play"] += 1
    if m["wr"] >= 0.5: arch_stats[m["arch"]]["win"] += 1
for arch in sorted(arch_stats.keys(), key=lambda a: -arch_stats[a]["win"]/max(1,arch_stats[a]["play"])):
    s = arch_stats[arch]
    if s["play"] > 0:
        print(f"   {arch:<20} {s['win']/s['play']:.0%} match vinti  ({s['win']}/{s['play']})")

# 6) Mixed cross-archetype risultati significativi
print(f"\n## 6. MIXED CROSS-ARCH (quality vs quantity, comp realistiche)")
print(f"   {'Setup':<55} {'A_cost':>7} {'B_cost':>7} {'WR':>5} {'L':>5} {'T':>5}")
for m in [x for x in valid if x["arch"] == "mixed"]:
    lbl = m['team_a_label'][:53]
    print(f"   {lbl:<55} {m['cost_a']:>7} {m['cost_b']:>7} {m['wr']*100:>4.0f}% {m['lr']*100:>4.0f}% {m['tr']*100:>4.0f}%")
