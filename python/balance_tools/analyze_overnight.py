"""Analizza /tmp/overnight_balance_results.json: separa match validi da buggy,
fa breakdown per categoria.
"""
import json, sys
from collections import defaultdict

with open("/tmp/overnight_balance_results.json") as f:
    data = json.load(f)

matchups = data["matchups"]
print(f"Total matchups: {len(matchups)}\n")

# Triage: matchup VALIDI (giocati davvero) vs SOSPETTI (terminano in 2-4 step)
valid = [m for m in matchups if m["avg_steps"] >= 30]
suspect = [m for m in matchups if m["avg_steps"] < 30]

print(f"VALID (avg_steps≥30): {len(valid)}")
print(f"SUSPECT (avg_steps<30): {len(suspect)}")
print()

# Pattern dei sospetti: che dimensione team avevano?
print("--- SUSPECT pattern (avg_steps<30) ---")
sus_size_counts = defaultdict(int)
for m in suspect:
    key = (len(m["team_a"]), len(m["team_b"]))
    sus_size_counts[key] += 1
for key in sorted(sus_size_counts.keys()):
    print(f"  size {key[0]} vs {key[1]}: {sus_size_counts[key]} matchup")

print(f"\nMin team_size in valid: {min(min(len(m['team_a']), len(m['team_b'])) for m in valid) if valid else 'N/A'}")
print(f"Max team_size in valid: {max(max(len(m['team_a']), len(m['team_b'])) for m in valid) if valid else 'N/A'}")
print(f"Min team_size in suspect: {min(min(len(m['team_a']), len(m['team_b'])) for m in suspect) if suspect else 'N/A'}")
print(f"Max team_size in suspect: {max(max(len(m['team_a']), len(m['team_b'])) for m in suspect) if suspect else 'N/A'}")

# Risultati VALIDI raggruppati
print("\n\n========== VALID MATCHUP RESULTS ==========\n")

# Per archetipo + budget
by_arch_budget = defaultdict(list)
for m in valid:
    by_arch_budget[(m["arch"], m["budget"])].append(m)

for (arch, budget), ms in sorted(by_arch_budget.items()):
    print(f"\n## {arch} budget={budget} ({len(ms)} matches)")
    print(f"{'A':<35} {'B':<35} {'WR':>5} {'L':>5} {'T':>5} {'steps':>6}")
    # Ordina per WR
    for m in sorted(ms, key=lambda x: -x['wr']):
        la = m['team_a_label'][:33]
        lb = m['team_b_label'][:33]
        print(f"  {la:<33} {lb:<33} {m['wr']*100:>4.0f}% {m['lr']*100:>4.0f}% {m['tr']*100:>4.0f}%  {m['avg_steps']:>5.0f}")

# Mixed valid
print("\n\n## MIXED comp (valid only)")
print(f"{'Setup':<55} {'A_cost':>7} {'B_cost':>7} {'WR':>5} {'L':>5} {'T':>5} {'steps':>6}")
for m in valid:
    if m["arch"] == "mixed":
        lbl = m['team_a_label'][:53]
        print(f"  {lbl:<53} {m['cost_a']:>7} {m['cost_b']:>7} {m['wr']*100:>4.0f}% {m['lr']*100:>4.0f}% {m['tr']*100:>4.0f}%  {m['avg_steps']:>5.0f}")
