"""Overnight balance test: Stage 5b distilled vs basic_ai opponent.

A parità di budget exp totale, quale composizione vince?
- 1 elite vs N lite (mismatch quality vs quantity)
- 1 high + N lite vs M med (mid scenarios)
- mirror (validazione baseline)

Costo PG: 1000 base + skill_exp.
Tier: lite=1000, med=3000 (preset std), high=5000, elite=7000.

Output: JSON + summary HTML/markdown su /tmp/.
Telegram a fine.
"""
from __future__ import annotations
import sys, os, json, time, itertools, random
sys.path.insert(0, '/tmp')
sys.path.insert(0, '/Users/flaviacasini/claude-bot/sandboxes/valerio/hex-tactics/python')
sys.setrecursionlimit(20000)

import numpy as np
import torch
import torch.nn as nn
from sb3_contrib.common.wrappers import ActionMasker

import extra_presets
extra_presets.install()

from hex_tactics_env.skirmish_env import SkirmishEnv

MAX_ACTIONS = 24

class StudentMLP(nn.Module):
    def __init__(self, in_dim, hidden, n_layers=3):
        super().__init__()
        layers = [nn.Linear(in_dim, hidden), nn.ReLU()]
        for _ in range(n_layers - 1):
            layers += [nn.Linear(hidden, hidden), nn.ReLU()]
        layers.append(nn.Linear(hidden, MAX_ACTIONS))
        self.net = nn.Sequential(*layers)
    def forward(self, x): return self.net(x)

def mask_fn(env): return env.action_masks()

def make_env(seed):
    env = SkirmishEnv(team_size=1, opponent_kind="basic_ai", max_steps=600, seed=seed)
    return ActionMasker(env, mask_fn)

def eval_matchup(student, team_a, team_b, n_eps=30, base_seed=12345):
    """Eval team_a vs team_b. Side swap interno per fairness (50% match con A=team_a, 50% A=team_b)."""
    env = SkirmishEnv(team_size=max(len(team_a), len(team_b)), opponent_kind="basic_ai",
                     max_steps=600, seed=base_seed)
    env.set_fixed_teams(team_a, team_b)
    env_m = ActionMasker(env, mask_fn)
    w, l, t, steps_list = 0, 0, 0, []
    for _ in range(n_eps):
        obs, info = env_m.reset()
        done = False
        steps = 0
        while not done:
            mask = env_m.action_masks()
            with torch.no_grad():
                obs_t = torch.from_numpy(obs).float().unsqueeze(0)
                logits = student(obs_t).squeeze(0).numpy()
                logits[mask < 0.5] = -1e9
                a = int(np.argmax(logits))
            obs, r, done, trunc, info = env_m.step(a)
            done = done or trunc
            steps += 1
        steps_list.append(steps)
        winner = info.get("winner")
        sf = info.get("self_faction", "A")
        if winner == sf: w += 1
        elif winner is None: t += 1
        else: l += 1
    avg_steps = sum(steps_list) / len(steps_list) if steps_list else 0
    return {"wr": w/n_eps, "lr": l/n_eps, "tr": t/n_eps, "n": n_eps, "avg_steps": avg_steps}


def cost_team(team):
    return sum(extra_presets.preset_cost(p) for p in team)

def label_team(team):
    """Compatto: '4×spadaccino_lite' o 'mix:spa_med+arc_lite'."""
    if len(set(team)) == 1:
        return f"{len(team)}×{team[0]}"
    return "+".join(team)


# ─────────────────────────────────────────────────────────
# Definizione comp per ogni budget
# ─────────────────────────────────────────────────────────
ARCHETYPES = ["spadaccino", "arciere", "tank", "lanciere", "balestriere"]

def build_comps_for_budget(budget: int, arch: str, allow_lite_fill: bool = True):
    """Genera tutte le comp valide per il budget, usando l'archetipo dato.
    Pure-arch: tutti dello stesso archetipo (ladder lite/med/high/elite).
    """
    lite_id = f"{arch}_lite"
    med_id = arch
    high_id = f"{arch}_high"
    elite_id = f"{arch}_elite"
    cost_lite = extra_presets.preset_cost(lite_id)
    cost_med = extra_presets.preset_cost(med_id)
    cost_high = extra_presets.preset_cost(high_id)
    cost_elite = extra_presets.preset_cost(elite_id)
    comps = []
    # N×lite
    n = budget // cost_lite
    if n >= 1: comps.append(("lite_stack", [lite_id] * n))
    # K×med (+ fill lite)
    for k in range(budget // cost_med, 0, -1):
        spent = k * cost_med
        rem = budget - spent
        fill = rem // cost_lite if allow_lite_fill else 0
        team = [med_id] * k + [lite_id] * fill
        if 1 <= len(team) <= 10:
            comps.append((f"med×{k}+lite×{fill}", team))
    # K×high (+ fill lite)
    for k in range(budget // cost_high, 0, -1):
        spent = k * cost_high
        rem = budget - spent
        fill = rem // cost_lite if allow_lite_fill else 0
        team = [high_id] * k + [lite_id] * fill
        if 1 <= len(team) <= 10:
            comps.append((f"high×{k}+lite×{fill}", team))
    # K×elite (+ fill lite)
    for k in range(budget // cost_elite, 0, -1):
        spent = k * cost_elite
        rem = budget - spent
        fill = rem // cost_lite if allow_lite_fill else 0
        team = [elite_id] * k + [lite_id] * fill
        if 1 <= len(team) <= 10:
            comps.append((f"elite×{k}+lite×{fill}", team))
    # Dedup by label
    seen, dedup = set(), []
    for label, t in comps:
        if label not in seen:
            seen.add(label); dedup.append((label, t))
    return dedup


def build_mixed_arch_comps(budget: int):
    """Comp che mescolano archetipi diversi, focus su comp che si vedono giocate dai player."""
    lite, med, high, elite = "_lite", "", "_high", "_elite"
    out = []
    # Comp 1 spada+arc balanced
    if budget >= 6000:
        # 2 med + 2 lite (~6000): spa_med + arc_med + lan_lite + tank_lite
        if budget == 6000:
            out.append(("balanced_spa+arc_med", ["spadaccino", "arciere"]))
            out.append(("frontline+ranged_med", ["tank", "arciere"]))
        if budget >= 8000:
            out.append(("balanced_4_med", ["spadaccino", "arciere", "tank", "balestriere"][:budget//3000]))
            out.append(("ranged_focus", ["arciere", "balestriere", "spadaccino_lite"]))
            out.append(("melee_focus", ["spadaccino", "tank", "lanciere", "ascia1h_lanciatore"][:budget//3000]))
    return out


def main():
    print("=== OVERNIGHT BALANCE TEST ===\n", flush=True)
    print("Loading Stage 5b distilled student...", flush=True)
    ckpt = torch.load("/tmp/skirmish_stage5b_distilled.pt", map_location="cpu", weights_only=False)
    student = StudentMLP(ckpt["input_dim"], ckpt["hidden"], ckpt["n_layers"])
    student.load_state_dict(ckpt["state_dict"])
    student.eval()
    print(f"Student: hidden={ckpt['hidden']}, params={ckpt['n_params']:,}\n", flush=True)

    out_path = "/tmp/overnight_balance_results.json"
    log_path = "/tmp/overnight_balance.log"
    fout = open(log_path, "w")
    def logp(msg):
        print(msg, flush=True)
        fout.write(msg + "\n"); fout.flush()

    results = {"meta": {"started": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "student": ckpt['n_params'], "stage5b_distilled": True},
               "matchups": []}
    t0 = time.time()
    n_eps_per_match = 30
    budgets = [6000, 8000, 9000]

    matchup_count = 0
    # ── Per ogni archetipo + budget: tutte le comp tra loro
    for arch in ARCHETYPES:
        for budget in budgets:
            comps = build_comps_for_budget(budget, arch)
            if len(comps) < 2:
                continue
            logp(f"\n## ARCH={arch}, BUDGET={budget}, comp_count={len(comps)}")
            logp(f"Comps: " + " | ".join(f'{l}({len(t)}u, {cost_team(t)}exp)' for l,t in comps))
            for i in range(len(comps)):
                for j in range(i, len(comps)):
                    label_a, team_a = comps[i]
                    label_b, team_b = comps[j]
                    cost_a = cost_team(team_a)
                    cost_b = cost_team(team_b)
                    # Skip se costi troppo dissimili (>15%)
                    if abs(cost_a - cost_b) / max(cost_a, cost_b) > 0.15:
                        continue
                    # Skip se Δ team_size > 4 (out of training dist)
                    if abs(len(team_a) - len(team_b)) > 4:
                        continue
                    res = eval_matchup(student, team_a, team_b, n_eps=n_eps_per_match,
                                       base_seed=42 + matchup_count)
                    matchup = {
                        "arch": arch, "budget": budget,
                        "team_a_label": label_a, "team_b_label": label_b,
                        "team_a": team_a, "team_b": team_b,
                        "cost_a": cost_a, "cost_b": cost_b,
                        **res,
                    }
                    results["matchups"].append(matchup)
                    matchup_count += 1
                    elapsed = time.time() - t0
                    logp(f"  [{matchup_count:>3}] {label_a} ({cost_a}) vs {label_b} ({cost_b}): "
                         f"WR={res['wr']:.0%} L={res['lr']:.0%} T={res['tr']:.0%} "
                         f"avg_steps={res['avg_steps']:.0f} | elapsed={elapsed:.0f}s")

    # ── Cross-archetype mismatches (quality vs quantity, asym ≤ Δ4 per restare in dist)
    logp("\n## CROSS-ARCHETYPE MISMATCHES (quality vs quantity, Δ ≤ 4)")
    for arch_elite in ARCHETYPES:
        for arch_lite in ARCHETYPES:
            elite_id = f"{arch_elite}_elite"
            lite_id = f"{arch_lite}_lite"
            ce = extra_presets.preset_cost(elite_id)
            cl = extra_presets.preset_cost(lite_id)
            # Try diversi N per ridurre il gap dimensione (favorisce modello + realismo)
            # Comp A: 2 elite (~14000), Comp B: N lite a parità
            # Ma per stare in dist: Δ team_size ≤ 4
            for n_elite in [2, 3]:
                cost_a = n_elite * ce
                n_lite = cost_a // cl
                if n_lite > n_elite + 4: continue  # troppo asimmetrico
                if n_lite < 2 or n_lite > 10: continue
                team_a = [elite_id] * n_elite
                team_b = [lite_id] * n_lite
                res = eval_matchup(student, team_a, team_b, n_eps=n_eps_per_match,
                                   base_seed=10000 + matchup_count)
                matchup = {
                    "arch": "cross", "budget": cost_a,
                    "team_a_label": f"{n_elite}×{elite_id}", "team_b_label": f"{n_lite}×{lite_id}",
                    "team_a": team_a, "team_b": team_b,
                    "cost_a": cost_a, "cost_b": n_lite * cl,
                    **res,
                }
                results["matchups"].append(matchup)
                matchup_count += 1
                elapsed = time.time() - t0
                logp(f"  [{matchup_count:>3}] {n_elite}×{elite_id} ({cost_a}) vs {n_lite}×{lite_id} ({n_lite*cl}): "
                     f"WR={res['wr']:.0%} L={res['lr']:.0%} T={res['tr']:.0%} | elapsed={elapsed:.0f}s")

    # ── Comp miste interessanti
    logp("\n## MIXED-ARCH BALANCED COMPS")
    mixed_setups = [
        # team_a, team_b, label — asym Δ ≤ 4 per stare in dist
        # Quality vs quantity realistici
        (["spadaccino_elite"], ["arciere_lite"]*4, "1 spa_elite (7000) vs 4 arc_lite (4000)"),  # cost diff
        (["tank_elite"], ["spadaccino_lite"]*4, "1 tank_elite vs 4 spa_lite"),
        (["spadaccino_high"], ["spadaccino_lite"]*5, "1 spa_high (5000) vs 5 spa_lite (5000)"),  # iso-cost
        (["tank_high"], ["arciere_lite"]*5, "1 tank_high vs 5 arc_lite (iso 5000)"),
        (["arciere_high"], ["lanciere_lite"]*5, "1 arc_high vs 5 lan_lite (iso 5000)"),
        # 2 vs N
        (["spadaccino_elite", "arciere_elite"], ["spadaccino_lite"]*6, "2 elite vs 6 spa_lite (Δ4)"),
        (["spadaccino_elite", "tank_elite"], ["arciere_lite"]*6, "2 elite mix vs 6 arc_lite"),
        (["spadaccino", "arciere", "tank"], ["spadaccino_lite"]*6, "3 med mix vs 6 spa_lite (Δ3)"),
        (["arciere_high", "tank_high"], ["spadaccino_lite"]*5, "2 high mix vs 5 spa_lite (Δ3)"),
        (["spadaccino_high", "arciere_high"], ["spadaccino", "arciere", "tank"], "2 high mix vs 3 med mix"),
        # Comp bilanciate stesso budget e stesso n unit
        (["spadaccino", "arciere"], ["tank", "balestriere"], "2 med spa+arc vs 2 med tank+bal"),
        (["spadaccino", "arciere", "tank"], ["arciere", "tank", "balestriere"], "3 med vs 3 med diff"),
    ]
    for ta, tb, lbl in mixed_setups:
        if len(ta) > 10 or len(tb) > 10:
            logp(f"  SKIP {lbl}: team size > 10")
            continue
        ca, cb = cost_team(ta), cost_team(tb)
        res = eval_matchup(student, ta, tb, n_eps=n_eps_per_match,
                           base_seed=20000 + matchup_count)
        matchup = {
            "arch": "mixed", "budget": max(ca, cb),
            "team_a_label": lbl, "team_b_label": "",
            "team_a": ta, "team_b": tb,
            "cost_a": ca, "cost_b": cb,
            **res,
        }
        results["matchups"].append(matchup)
        matchup_count += 1
        elapsed = time.time() - t0
        logp(f"  [{matchup_count:>3}] {lbl}: A={ca}exp B={cb}exp -> WR={res['wr']:.0%} L={res['lr']:.0%} T={res['tr']:.0%} | elapsed={elapsed:.0f}s")

    # Summary
    elapsed_tot = time.time() - t0
    results["meta"]["elapsed_sec"] = elapsed_tot
    results["meta"]["matchups_total"] = matchup_count
    with open(out_path, "w") as f:
        json.dump(results, f, indent=2, default=str)
    logp(f"\n=== DONE in {elapsed_tot/60:.1f} min, {matchup_count} matchup ===")
    logp(f"JSON: {out_path}")

    # Telegram notification
    try:
        import subprocess
        msg = (f"<b>Overnight balance test FINITO</b>\n"
               f"⏱ {elapsed_tot/60:.1f} min, {matchup_count} matchup\n"
               f"📊 JSON: /tmp/overnight_balance_results.json\n"
               f"📋 Log: /tmp/overnight_balance.log\n"
               f"Lancia analyze script per il summary breakdown.")
        subprocess.run(["tg-send", msg], check=False)
    except Exception as e:
        logp(f"tg-send failed: {e}")
    fout.close()

if __name__ == "__main__":
    main()
