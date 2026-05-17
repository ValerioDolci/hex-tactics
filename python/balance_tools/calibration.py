"""FASE 1 — Calibrazione costo base PG con skill auto-esplorate.

Obiettivo: trovare il valore di "costo base PG" che produce il sistema
più bilanciato (WR vicino 50%, basso tie, no archetype dominante).

Approccio:
1. Per ogni costo_base ∈ {500, 1000, 1500, 2000}:
   - Per ogni budget ∈ {3000, 5000, 8000}: skill_budget = budget - costo_base
   - Per ogni archetipo (5), genero 5 build random con skill compatibili
   - Eval cross-matchup iso-budget (5 arch × 5 build = 25 build/budget)
   - Mat: NvN simmetrico, 30 ep ognuno, AI-vs-AI (Stage 5c distilled)
2. Score di bilanciamento:
   - balance_pct: % match con WR ∈ [40, 60]
   - decisive_pct: % match con tie < 30%
   - std_wr: dispersione WR (lower = più bilanciato)
   - balance_score = balance_pct × decisive_pct / (std_wr + 0.01)
3. Best costo_base = quello che massimizza balance_score.

Note:
- Skill generate sono COMPATIBILI con archetipo (whitelist per archetype)
- Build hanno gear standard (preset basic), variano solo skill
- AI-vs-AI con Stage 5c (più robusto su asym + ts5)
- Cap round 12 (game design fisso)
"""
from __future__ import annotations
import sys, os, json, random, time, math
sys.path.insert(0, '/Users/flaviacasini/claude-bot/sandboxes/valerio/hex-tactics/python')
sys.setrecursionlimit(20000)

from typing import Tuple, List, Dict, Optional
from dataclasses import dataclass, field
import numpy as np
import torch
import torch.nn as nn

from hex_tactics.data.presets import PresetSpec, PresetSkillSpec, get_preset as _orig_get_preset
import hex_tactics.data.presets as _presets_mod
import cfr.skirmish_game_model as _gm
from hex_tactics.entities.skill import compute_skill_cost, SKILL_COSTS


# ─────────────────────────────────────────────────────────────────
# Skill compatibility: per ogni archetipo, lista di (spec_tuple, applicable_modifiers)
# spec_tuple = (abilita, azione, classe_oggetto)
# Compatible skill = ha SENSO per il PG (es. arciere non vuole +1tiro [parare])
# ─────────────────────────────────────────────────────────────────
ARCHETYPE_SKILL_SPECS: Dict[str, List[Tuple[Optional[str], Optional[str], Optional[str]]]] = {
    "spadaccino": [
        # No-spec generics (universal modifiers like -1imp)
        (None, None, None),
        # Forza/agilità + spade
        ("forza", "attaccare", "spade"),
        ("agilità", "attaccare", "spade"),
        (None, "attaccare", "spade"),
        (None, "parare", "spade"),
        # Slancio
        ("agilità", "slancio", None),
        (None, "slancio", None),
        # Armature
        (None, None, "armature"),
        # Schiva (con armatura media puoi schivare)
        ("agilità", "schivare", None),
    ],
    "arciere": [
        (None, None, None),
        ("agilità", "attaccare", "archi"),
        (None, "attaccare", "archi"),
        ("agilità", "slancio", None),
        (None, "slancio", None),
        # Pugnale offhand
        (None, "parare", "pugnali"),
        # Armature leggera
        (None, None, "armature"),
        # Schiva
        ("agilità", "schivare", None),
    ],
    "tank": [
        (None, None, None),
        ("forza", "attaccare", "mazze"),
        (None, "attaccare", "mazze"),
        (None, "parare", "scudi"),
        ("forza", "parare", None),
        # Armature
        (None, None, "armature"),
        (None, None, "scudi"),
        ("forza", "slancio", None),
        (None, "slancio", None),
    ],
    "lanciere": [
        (None, None, None),
        ("forza", "attaccare", "lance"),
        ("agilità", "attaccare", "lance"),
        (None, "attaccare", "lance"),
        (None, "parare", "scudi"),
        (None, "parare", "lance"),
        ("agilità", "slancio", None),
        (None, "slancio", None),
        (None, None, "armature"),
        (None, None, "scudi"),
    ],
    "balestriere": [
        (None, None, None),
        (None, "attaccare", "balestre"),
        ("agilità", "attaccare", "balestre"),
        ("agilità", "slancio", None),
        (None, "slancio", None),
        # Reload
        (None, "ricaricare", "balestre"),
        # Pugnale offhand
        (None, "parare", "pugnali"),
        (None, None, "armature"),
        ("agilità", "schivare", None),
    ],
}

ARCHETYPES = list(ARCHETYPE_SKILL_SPECS.keys())

# Modifiers da samplare (escluso +1dado che costa 3600 base, troppo caro per budget bassi)
SAMPLE_MODIFIERS = ["-1impedimento", "+1tiro", "+1dadomax", "+1dado"]
# Weights: -1imp molto frequente (utile sempre), +1tiro frequente, +1dadomax raro, +1dado raro
MOD_WEIGHTS = [0.35, 0.40, 0.15, 0.10]
# Bias level: lv1 più comune, lv2 OK, lv3 raro
LEVEL_WEIGHTS = [0.6, 0.3, 0.1]
LEVEL_CHOICES = [1, 2, 3]


# Base presets (med standard) per ogni archetipo — fonte di gear + skill base
ARCHETYPE_BASE_PRESET: Dict[str, str] = {
    "spadaccino": "spadaccino",
    "arciere": "arciere",
    "tank": "tank",
    "lanciere": "lanciere",
    "balestriere": "balestriere",
}


def _spec_count(spec_tuple: Tuple) -> int:
    return sum(1 for x in spec_tuple if x is not None)


def gen_random_build(archetype: str, skill_budget: int, seed: int,
                     gear_only: bool = False) -> Tuple[List[PresetSkillSpec], int]:
    """Genera skill list per il PG, campionando random skill compatibili
    fino a saturare il budget.

    Args:
        skill_budget: exp disponibile per le skill (= budget_totale - costo_base)
        gear_only: se True, restituisce 0 skill (PG nudo)

    Returns:
        (skills, spent)
    """
    if gear_only or skill_budget <= 0:
        return [], 0

    rng = random.Random(seed)
    specs_pool = ARCHETYPE_SKILL_SPECS[archetype]
    skills = []
    spent = 0
    seen_keys = set()
    attempts = 0
    max_attempts = 100

    while spent < skill_budget and attempts < max_attempts:
        spec = rng.choices(specs_pool, k=1)[0]
        mod = rng.choices(SAMPLE_MODIFIERS, weights=MOD_WEIGHTS, k=1)[0]
        level = rng.choices(LEVEL_CHOICES, weights=LEVEL_WEIGHTS, k=1)[0]
        sc = _spec_count(spec)
        cost = compute_skill_cost(mod, level, sc)

        # Check budget
        if spent + cost > skill_budget * 1.05:  # tolleranza 5% sopra
            attempts += 1
            continue

        # Check duplicate (same mod + same spec → would stack levels)
        # Simplification: skip se chiave esatta già presente
        key = f"{mod}|{spec[0] or ''}|{spec[1] or ''}|{spec[2] or ''}"
        if key in seen_keys:
            attempts += 1
            continue

        skills.append(PresetSkillSpec(
            modifier=mod, level=level, cost=cost,
            abilita=spec[0], azione=spec[1], classe_oggetto=spec[2],
        ))
        seen_keys.add(key)
        spent += cost
        attempts = 0  # reset on success

    return skills, spent


def make_random_preset(archetype: str, skill_budget: int, seed: int,
                       suffix: str = "rand") -> PresetSpec:
    """Crea un PresetSpec con gear standard archetipo + skill random."""
    base = _orig_get_preset(ARCHETYPE_BASE_PRESET[archetype])
    if base is None:
        raise ValueError(f"Base preset {archetype} non trovato")
    skills, spent = gen_random_build(archetype, skill_budget, seed)
    return PresetSpec(
        id=f"{archetype}_{suffix}_s{seed}",
        name=f"{archetype} {suffix} {seed}",
        description=f"Auto-generato. Skill exp spent: {spent}/{skill_budget}",
        weapon=base.weapon, offhand=base.offhand, armor=base.armor,
        thrown_inventory=base.thrown_inventory, backup_weapon=base.backup_weapon,
        skills=tuple(skills),
    )


# ─────────────────────────────────────────────────────────────────
# Monkey-patch get_preset per esporre i preset random generati
# ─────────────────────────────────────────────────────────────────
_GENERATED_PRESETS: Dict[str, PresetSpec] = {}


def _patched_get_preset(id_: str):
    if id_ in _GENERATED_PRESETS:
        return _GENERATED_PRESETS[id_]
    return _orig_get_preset(id_)


def install_patch():
    _presets_mod.get_preset = _patched_get_preset
    _gm.get_preset = _patched_get_preset


def register_preset(p: PresetSpec):
    _GENERATED_PRESETS[p.id] = p


# ─────────────────────────────────────────────────────────────────
# Eval: 2 build vs basic_ai (proxy: il modello distillato gioca entrambi)
# AI-vs-AI tramite SkirmishGameModel diretto (no env wrapper, no max_steps issue)
# ─────────────────────────────────────────────────────────────────
class StudentMLP(nn.Module):
    def __init__(self, in_dim, hidden, n_layers=3):
        super().__init__()
        layers = [nn.Linear(in_dim, hidden), nn.ReLU()]
        for _ in range(n_layers - 1):
            layers += [nn.Linear(hidden, hidden), nn.ReLU()]
        layers.append(nn.Linear(hidden, 24))
        self.net = nn.Sequential(*layers)
    def forward(self, x): return self.net(x)


def load_student(path: str) -> StudentMLP:
    ckpt = torch.load(path, map_location='cpu', weights_only=False)
    s = StudentMLP(ckpt['input_dim'], ckpt['hidden'], ckpt['n_layers'])
    s.load_state_dict(ckpt['state_dict']); s.eval()
    return s


def student_action(state, model, player, student) -> int:
    obs = model.obs_features(state, player)
    legal = model.legal_actions(state)
    mask = np.zeros(24, dtype=np.int8)
    for a in legal:
        if 0 <= a < 24: mask[a] = 1
    if mask.sum() == 0: return 0
    with torch.no_grad():
        ot = torch.from_numpy(obs).float().unsqueeze(0)
        lg = student(ot).squeeze(0).numpy()
        lg[mask < 0.5] = -1e9
        return int(np.argmax(lg))


def eval_matchup(team_a: List[str], team_b: List[str], student,
                 n_eps: int = 20, base_seed: int = 42,
                 opponent: str = "basic_ai") -> Dict:
    """Eval team_a vs team_b. Alterna chi GIOCA team_a (student o basic_ai)
    e su quale lato (A o B). 4 combinazioni → bilanciato sul side bias
    e sull'opponent skill bias.

    Returns: WR(team_a) = vittorie del team_a sui n_ep totali.
    """
    from cfr.skirmish_game_model import SkirmishGameModel, PLAYER_A, PLAYER_B, PLAYER_CHANCE
    from hex_tactics_env.skirmish_env import basicai_opponent_via_state
    import random as _r
    model = SkirmishGameModel(seed=base_seed)
    w, l, t, sc, hp_diff = 0, 0, 0, [], []
    for ep in range(n_eps):
        # 4 combinazioni alternate: (team_a su side X, giocato da Y)
        mode = ep % 4
        if mode == 0:    # team_a=A, giocato da student
            ta, tb, team_a_side, team_a_played_by_student = team_a, team_b, 'A', True
        elif mode == 1:  # team_a=B, giocato da student
            ta, tb, team_a_side, team_a_played_by_student = team_b, team_a, 'B', True
        elif mode == 2:  # team_a=A, giocato da basic_ai
            ta, tb, team_a_side, team_a_played_by_student = team_a, team_b, 'A', False
        else:            # team_a=B, giocato da basic_ai
            ta, tb, team_a_side, team_a_played_by_student = team_b, team_a, 'B', False

        # Chi gioca quale fazione
        if team_a_side == 'A':
            a_played_by_student = team_a_played_by_student
        else:
            a_played_by_student = not team_a_played_by_student

        state = model.reset_skirmish(ta, tb, seed=base_seed + ep * 1000)
        steps = 0
        opp_rng = _r.Random(base_seed + ep * 7919)
        while not model.is_terminal(state) and steps < 1500:
            cur = state.current_player()
            if cur == PLAYER_CHANCE or cur == -1:
                state = model.step(state, 0)
                steps += 1
                continue
            cur_side = 'A' if cur == PLAYER_A else 'B'
            this_is_student = (cur_side == 'A' and a_played_by_student) or \
                              (cur_side == 'B' and not a_played_by_student)
            if this_is_student:
                a = student_action(state, model, cur, student)
            else:
                a = basicai_opponent_via_state(state, model, opp_rng) if opponent == "basic_ai" \
                    else student_action(state, model, cur, student)
            state = model.step(state, a)
            steps += 1
        sc.append(steps)
        winner = state.game_state.winner  # 'A', 'B', or None
        if winner == team_a_side: w += 1
        elif winner is None: t += 1
        else: l += 1
        hp_a = sum(u.hp for u in state.game_state.units.values() if u.faction == team_a_side)
        opp_side = 'B' if team_a_side == 'A' else 'A'
        hp_b = sum(u.hp for u in state.game_state.units.values() if u.faction == opp_side)
        hp_diff.append(hp_a - hp_b)
    return {
        'wr': w/n_eps, 'lr': l/n_eps, 'tr': t/n_eps,
        'avg_steps': sum(sc)/len(sc),
        'avg_hp_diff': sum(hp_diff)/len(hp_diff),
    }


# ─────────────────────────────────────────────────────────────────
# Calibration sweep
# ─────────────────────────────────────────────────────────────────

@dataclass
class CalibrationResult:
    cost_base: int
    budget: int
    n_matchups: int
    avg_wr: float
    avg_wr_dist_from_50: float  # |wr - 0.5| medio, lower = più bilanciato
    std_wr: float
    balance_pct: float  # % match con WR ∈ [0.35, 0.65]
    decisive_pct: float  # % match con tie < 0.4
    avg_tie: float
    balance_score: float  # decisive_pct × (1 - avg_wr_dist_from_50 × 2)


def compute_balance_score(matchups: List[Dict]) -> Dict[str, float]:
    """Score basato su hp_diff (più robusto di WR/L/T che soffrono di tie inflation).

    hp_diff = HP_residui_team_a - HP_residui_team_b. Range tipico ±60 (3 unit×20 hp).
    Equilibrio = hp_diff vicino a 0 (entrambi i lati subiscono damage simile).

    Score = (1 - |normalized hp_diff|) × decisive_factor
    """
    if not matchups:
        return {'avg_wr': 0, 'avg_hp_diff': 0, 'abs_hp_diff': 0,
                'std_hp_diff': 0, 'fair_pct': 0,
                'avg_tie': 1, 'balance_score': 0}
    wrs = [m['wr'] for m in matchups]
    ties = [m['tr'] for m in matchups]
    hp_diffs = [m.get('avg_hp_diff', 0) for m in matchups]
    avg_wr = sum(wrs) / len(wrs)
    avg_tie = sum(ties) / len(ties)
    avg_hp_diff = sum(hp_diffs) / len(hp_diffs)
    abs_hp_diff = sum(abs(h) for h in hp_diffs) / len(hp_diffs)
    std_hp_diff = math.sqrt(sum((h - avg_hp_diff)**2 for h in hp_diffs) / len(hp_diffs))
    # "fair_pct" = % matchup con |hp_diff| < 20 (un teams meno di 1 unit dell'altro)
    fair_pct = sum(1 for h in hp_diffs if abs(h) < 20) / len(hp_diffs)
    # Score: premia hp_diff vicino a 0. 60 hp_diff = 0 score, 0 hp_diff = 1 score
    balance_score = max(0, 1 - abs_hp_diff / 60.0)
    return {'avg_wr': avg_wr, 'avg_hp_diff': avg_hp_diff, 'abs_hp_diff': abs_hp_diff,
            'std_hp_diff': std_hp_diff, 'fair_pct': fair_pct,
            'avg_tie': avg_tie, 'balance_score': balance_score}


def calibrate(cost_bases: List[int], budgets: List[int], team_sizes: List[int],
              n_builds_per_arch: int, n_eps: int, student_path: str,
              seed: int = 42) -> List[Dict]:
    install_patch()
    student = load_student(student_path)
    print(f"Loaded student: {sum(p.numel() for p in student.parameters()):,} params", flush=True)

    rng = random.Random(seed)
    results = []
    matchup_log = []
    t0 = time.time()
    total_matchups = 0

    for cost_base in cost_bases:
        for budget in budgets:
            skill_budget = budget - cost_base
            if skill_budget < 100:
                print(f"\n## cost_base={cost_base} budget={budget}: skill_budget={skill_budget}, SKIP", flush=True)
                continue

            print(f"\n## cost_base={cost_base} budget={budget} (skill_budget={skill_budget})", flush=True)
            # Generate builds per archetype
            builds_by_arch: Dict[str, List[str]] = {}
            for arch in ARCHETYPES:
                ids = []
                for i in range(n_builds_per_arch):
                    s = seed * 1000 + cost_base * 100 + budget * 10 + i
                    p = make_random_preset(arch, skill_budget, seed=s, suffix=f"cb{cost_base}_b{budget}_{i}")
                    register_preset(p)
                    ids.append(p.id)
                builds_by_arch[arch] = ids

            # Eval mirror per archetype + cross-archetype (light)
            matchups_for_this = []
            for ts in team_sizes:
                # Mirror cross-build (within same archetype)
                for arch in ARCHETYPES:
                    bids = builds_by_arch[arch]
                    # Eval (i,j) pairs where i<j (no self-mirror, exhaustive too costly)
                    for i in range(len(bids)):
                        for j in range(i+1, len(bids)):
                            ta = [bids[i]] * ts
                            tb = [bids[j]] * ts
                            r = eval_matchup(ta, tb, student, n_eps=n_eps,
                                            base_seed=seed * 100000 + total_matchups)
                            matchups_for_this.append(r)
                            matchup_log.append({
                                'cost_base': cost_base, 'budget': budget, 'ts': ts,
                                'arch': arch, 'kind': 'mirror_cross_build',
                                'team_a': ta, 'team_b': tb, **r,
                            })
                            total_matchups += 1
                # Cross-archetype: 1 random build per arch vs another
                arch_pairs = [(a, b) for i, a in enumerate(ARCHETYPES) for b in ARCHETYPES[i+1:]]
                for a, b in arch_pairs:
                    bid_a = rng.choice(builds_by_arch[a])
                    bid_b = rng.choice(builds_by_arch[b])
                    ta = [bid_a] * ts
                    tb = [bid_b] * ts
                    r = eval_matchup(ta, tb, student, n_eps=n_eps,
                                    base_seed=seed * 100000 + total_matchups)
                    matchups_for_this.append(r)
                    matchup_log.append({
                        'cost_base': cost_base, 'budget': budget, 'ts': ts,
                        'arch': f'{a}_vs_{b}', 'kind': 'cross_arch',
                        'team_a': ta, 'team_b': tb, **r,
                    })
                    total_matchups += 1

            elapsed = time.time() - t0
            scores = compute_balance_score(matchups_for_this)
            print(f"  {len(matchups_for_this)} matchups, elapsed={elapsed:.0f}s")
            print(f"  avg_wr={scores['avg_wr']:.0%} avg_hp_diff={scores['avg_hp_diff']:+.1f} "
                  f"abs_hp_diff={scores['abs_hp_diff']:.1f} fair_pct={scores['fair_pct']:.0%} "
                  f"tie={scores['avg_tie']:.0%} → SCORE={scores['balance_score']:.3f}", flush=True)
            results.append({
                'cost_base': cost_base, 'budget': budget, 'n_matchups': len(matchups_for_this),
                **scores,
            })

    # Save JSON
    with open('/tmp/calibration_results.json', 'w') as f:
        json.dump({'summary': results, 'matchups': matchup_log}, f, indent=2, default=str)
    print(f"\n\n=== TOTAL: {total_matchups} matchups in {(time.time()-t0)/60:.1f} min ===", flush=True)
    print(f"JSON: /tmp/calibration_results.json")

    return results


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--cost-bases", default="500,1000,1500,2000")
    ap.add_argument("--budgets", default="3000,5000,8000")
    ap.add_argument("--team-sizes", default="3")  # 3v3 standard
    ap.add_argument("--n-builds", type=int, default=4)  # 4 build per archetipo
    ap.add_argument("--n-eps", type=int, default=15)  # 15 ep per matchup
    ap.add_argument("--student", default="/tmp/skirmish_stage5c_distilled.pt")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    cost_bases = [int(x) for x in args.cost_bases.split(',')]
    budgets = [int(x) for x in args.budgets.split(',')]
    team_sizes = [int(x) for x in args.team_sizes.split(',')]

    results = calibrate(cost_bases, budgets, team_sizes,
                        args.n_builds, args.n_eps, args.student, args.seed)

    # Aggregate per cost_base
    print("\n\n=== SUMMARY (aggregato per cost_base, media tra budget) ===")
    print(f"{'cost_base':>10} {'budget':>7} {'matchup':>8} {'avg_hp_diff':>12} {'abs_hp_diff':>12} {'fair%':>6} {'tie%':>5} {'score':>7}")
    by_cb = {}
    for r in results:
        by_cb.setdefault(r['cost_base'], []).append(r)
    for cb in sorted(by_cb.keys()):
        rows = by_cb[cb]
        for r in rows:
            print(f"{cb:>10} {r['budget']:>7} {r['n_matchups']:>8}  {r['avg_hp_diff']:>+11.1f}  {r['abs_hp_diff']:>11.1f}  {r['fair_pct']*100:>4.0f}%  {r['avg_tie']*100:>4.0f}%  {r['balance_score']:>7.3f}")
        avg_score = sum(r['balance_score'] for r in rows) / len(rows)
        avg_abs = sum(r['abs_hp_diff'] for r in rows) / len(rows)
        avg_fair = sum(r['fair_pct'] for r in rows) / len(rows)
        print(f"{cb:>10} {'AVG':>7} {'-':>8}  {'-':>12}  {avg_abs:>11.1f}  {avg_fair*100:>4.0f}%  {'-':>5}  {avg_score:>7.3f}")
        print()

    # Best
    if results:
        by_cb_avg = {cb: sum(r['balance_score'] for r in rows) / len(rows)
                    for cb, rows in by_cb.items()}
        best_cb = max(by_cb_avg, key=lambda k: by_cb_avg[k])
        print(f"\n🏆 BEST cost_base = {best_cb} (avg_score = {by_cb_avg[best_cb]:.3f})")


if __name__ == "__main__":
    main()
