"""Build generator — produce build PG sensate a vari budget exp.

Per ogni archetipo (7) × budget (6 livelli: 1000-7000) × 3 variants tematiche
= 126 build totali. Ognuna ha skill COMPATIBILI con archetipo (no +1tiro [archi]
su spadaccino).

3 variants:
  - "aggressive": max skill su attacco
  - "balanced":  mix atk/def/slancio/imp
  - "initiative": focus slancio + first strike

Tutte registrate via monkey-patch get_preset → utilizzabili nel pool training.
Costo PG = 1000 (base) + sum(skill.cost). Budget target = costo totale PG.
"""
from __future__ import annotations
import sys, os, random
from typing import List, Tuple, Optional, Dict
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.setrecursionlimit(20000)

from hex_tactics.data.presets import PresetSpec, PresetSkillSpec, get_preset as _orig_get_preset
import hex_tactics.data.presets as _presets_mod
import cfr.skirmish_game_model as _gm
from hex_tactics.entities.skill import compute_skill_cost


# ─────────────────────────────────────────────────────────────────
# Skill catalog per archetipo (whitelist sensata)
# Format: list of (modifier, azione, classe_oggetto, abilità)
# ─────────────────────────────────────────────────────────────────
ARCHETYPE_SKILLS: Dict[str, Dict[str, List[Tuple]]] = {
    "spadaccino": {
        "atk": [
            ("+1tiro", "attaccare", "spade", "forza"),
            ("+1tiro", "attaccare", "spade", None),
            ("+1dadomax", "attaccare", "spade", None),
            ("+1dado", "attaccare", "spade", None),
        ],
        "def": [
            ("+1tiro", "parare", "spade", None),
            ("+1tiro", "schivare", None, "agilità"),
        ],
        "slancio": [
            ("+1tiro", "slancio", None, "agilità"),
            ("+1dadomax", "slancio", None, "agilità"),
        ],
        "imp": [
            ("-1impedimento", None, None, None),
            ("-1impedimento", None, "spade", None),
            ("-1impedimento", None, "armature", None),
        ],
    },
    "arciere": {
        "atk": [
            ("+1tiro", "attaccare", "archi", "agilità"),
            ("+1tiro", "attaccare", "archi", None),
            ("+1dadomax", "attaccare", "archi", None),
            ("+1dado", "attaccare", "archi", None),
        ],
        "def": [
            ("+1tiro", "parare", "pugnali", None),  # offhand pugnale
            ("+1tiro", "schivare", None, "agilità"),
        ],
        "slancio": [
            ("+1tiro", "slancio", None, "agilità"),
            ("+1dadomax", "slancio", None, "agilità"),
        ],
        "imp": [
            ("-1impedimento", None, None, None),
            ("-1impedimento", None, "archi", None),
            ("-1impedimento", None, "armature", None),
        ],
    },
    "tank": {
        "atk": [
            ("+1tiro", "attaccare", "mazze", "forza"),
            ("+1tiro", "attaccare", "mazze", None),
            ("+1dado", "attaccare", "mazze", None),
        ],
        "def": [
            ("+1tiro", "parare", "scudi", None),
            ("+1dado", "parare", "scudi", None),
            ("+1dadomax", "parare", "scudi", None),
        ],
        "slancio": [
            ("+1tiro", "slancio", None, "forza"),
            ("+1tiro", "slancio", None, "agilità"),
            ("+1dadomax", "slancio", None, "agilità"),
        ],
        "imp": [
            ("-1impedimento", None, None, None),
            ("-1impedimento", None, "scudi", None),
            ("-1impedimento", None, "armature", None),
            ("-1impedimento", None, "mazze", None),
        ],
    },
    "lanciere": {
        "atk": [
            ("+1tiro", "attaccare", "lance", "forza"),
            ("+1tiro", "attaccare", "lance", "agilità"),
            ("+1tiro", "attaccare", "lance", None),
            ("+1dadomax", "attaccare", "lance", None),
            ("+1dado", "attaccare", "lance", None),
        ],
        "def": [
            ("+1tiro", "parare", "scudi", None),
            ("+1tiro", "parare", "lance", None),
        ],
        "slancio": [
            ("+1tiro", "slancio", None, "agilità"),
            ("+1dadomax", "slancio", None, "agilità"),
        ],
        "imp": [
            ("-1impedimento", None, None, None),
            ("-1impedimento", None, "armature", None),
            ("-1impedimento", None, "scudi", None),
            ("-1impedimento", None, "lance", None),
        ],
    },
    "giavellottiere": {
        "atk": [
            ("+1tiro", "attaccare", "giavellotti", "agilità"),
            ("+1tiro", "attaccare", "giavellotti", None),
            ("+1dadomax", "attaccare", "giavellotti", None),
            ("+1dado", "attaccare", "giavellotti", None),
        ],
        "def": [
            ("+1tiro", "parare", "scudi", None),
            ("+1tiro", "schivare", None, "agilità"),
        ],
        "slancio": [
            ("+1tiro", "slancio", None, "agilità"),
            ("+1dadomax", "slancio", None, "agilità"),
        ],
        "imp": [
            ("-1impedimento", None, None, None),
            ("-1impedimento", None, "armature", None),
            ("-1impedimento", None, "scudi", None),
            ("-1impedimento", None, "giavellotti", None),
        ],
    },
    "ascia1h_lanciatore": {
        "atk": [
            ("+1tiro", "attaccare", "asce", "forza"),
            ("+1tiro", "attaccare", "asce", None),
            ("+1dadomax", "attaccare", "asce", None),
            ("+1dado", "attaccare", "asce", None),
        ],
        "def": [
            ("+1tiro", "parare", "scudi", None),
            ("+1tiro", "schivare", None, "agilità"),
        ],
        "slancio": [
            ("+1tiro", "slancio", None, "agilità"),
            ("+1dadomax", "slancio", None, "agilità"),
        ],
        "imp": [
            ("-1impedimento", None, None, None),
            ("-1impedimento", None, "armature", None),
            ("-1impedimento", None, "asce", None),
        ],
    },
    "balestriere": {
        "atk": [
            ("+1tiro", "attaccare", "balestre", "agilità"),
            ("+1tiro", "attaccare", "balestre", None),
        ],
        "def": [
            ("+1tiro", "parare", "pugnali", None),
            ("+1tiro", "schivare", None, "agilità"),
        ],
        "slancio": [
            ("+1tiro", "slancio", None, "agilità"),
            ("+1dadomax", "slancio", None, "agilità"),
        ],
        "imp": [
            ("-1impedimento", None, None, None),
            ("-1impedimento", None, "balestre", None),
            ("-1impedimento", None, "armature", None),
        ],
        "ricarica": [
            ("+1tiro", "ricaricare", "balestre", None),
        ],
    },
}

# Distribuzione skill budget per variante tematica (frazione per categoria)
VARIANTS: Dict[str, Dict[str, float]] = {
    "aggressive": {"atk": 0.50, "def": 0.10, "slancio": 0.20, "imp": 0.20},
    "balanced":   {"atk": 0.30, "def": 0.30, "slancio": 0.20, "imp": 0.20},
    "initiative": {"atk": 0.20, "def": 0.10, "slancio": 0.50, "imp": 0.20},
}


def _try_add_skill(category_skills: List[Tuple], existing: Dict[Tuple, int],
                   budget_left: int, rng: random.Random,
                   max_level: int = 3) -> Optional[Tuple[Tuple, int, int]]:
    """Tenta di aggiungere o levellare una skill della categoria.
    Returns: (skill_key, new_level, cost_delta) o None se non possibile.
    """
    # Shuffle skill catalogue
    perm = list(category_skills)
    rng.shuffle(perm)
    for skill_key in perm:
        mod, az, cl, ab = skill_key
        spec_count = sum(1 for x in (az, cl, ab) if x is not None)
        cur_level = existing.get(skill_key, 0)
        if cur_level >= max_level:
            continue
        new_level = cur_level + 1
        # Costo: differenza tra cumulato new_level e cur_level
        new_cum = compute_skill_cost(mod, new_level, spec_count)
        cur_cum = compute_skill_cost(mod, cur_level, spec_count) if cur_level > 0 else 0
        delta = new_cum - cur_cum
        if delta <= budget_left:
            return (skill_key, new_level, delta)
    return None


def generate_build(archetype: str, total_budget: int, variant: str, seed: int) -> Tuple[List[PresetSpec], int]:
    """Genera una build per archetipo con budget totale = 1000 (base) + skill_cost.
    Returns: (skill_list, total_cost) — total_cost include il +1000 base.
    """
    BASE_COST = 1000
    skill_budget = total_budget - BASE_COST
    if skill_budget <= 0:
        return [], BASE_COST  # solo base, nessuna skill

    catalog = ARCHETYPE_SKILLS[archetype]
    weights = VARIANTS[variant]
    rng = random.Random(seed)

    # Skill cumulate: dict (skill_key) → level
    skills_cum: Dict[Tuple, int] = {}

    # Pass 1: alloca per categoria secondo weights
    spent = 0
    for cat, frac in weights.items():
        cat_budget = int(skill_budget * frac)
        cat_skills = catalog.get(cat, [])
        if not cat_skills: continue
        cat_spent = 0
        attempts = 0
        while cat_spent < cat_budget and attempts < 30:
            r = _try_add_skill(cat_skills, skills_cum, cat_budget - cat_spent, rng)
            if r is None:
                attempts += 1
                continue
            skill_key, new_level, delta = r
            skills_cum[skill_key] = new_level
            cat_spent += delta
            spent += delta

    # Pass 2: alloca resto a -1imp / +1tiro economici fino al budget
    remaining = skill_budget - spent
    extra_skills = catalog.get("imp", []) + catalog.get("atk", []) + catalog.get("def", [])
    attempts = 0
    while remaining > 0 and attempts < 40:
        r = _try_add_skill(extra_skills, skills_cum, remaining, rng)
        if r is None:
            attempts += 1
            continue
        skill_key, new_level, delta = r
        skills_cum[skill_key] = new_level
        spent += delta
        remaining -= delta

    # Costruisco PresetSkillSpec list
    out_skills = []
    for skill_key, level in skills_cum.items():
        mod, az, cl, ab = skill_key
        spec_count = sum(1 for x in (az, cl, ab) if x is not None)
        cost = compute_skill_cost(mod, level, spec_count)
        out_skills.append(PresetSkillSpec(
            modifier=mod, level=level, cost=cost,
            abilita=ab, azione=az, classe_oggetto=cl,
        ))

    return out_skills, BASE_COST + spent


def make_build_preset(archetype: str, total_budget: int, variant: str, seed: int) -> PresetSpec:
    """Crea PresetSpec usando gear del preset standard + skill generate."""
    base = _orig_get_preset(archetype)
    if base is None:
        raise ValueError(f"Preset base {archetype} non trovato")
    skills, actual_cost = generate_build(archetype, total_budget, variant, seed)
    return PresetSpec(
        id=f"{archetype}__b{total_budget}_{variant}_s{seed % 1000}",
        name=f"{archetype} {variant} b{total_budget}",
        description=f"Auto-generated build. Cost ~{actual_cost}/{total_budget} exp",
        weapon=base.weapon, offhand=base.offhand, armor=base.armor,
        thrown_inventory=base.thrown_inventory, backup_weapon=base.backup_weapon,
        skills=tuple(skills),
    )


# ─────────────────────────────────────────────────────────────────
# Monkey-patch get_preset
# ─────────────────────────────────────────────────────────────────
_GENERATED: Dict[str, PresetSpec] = {}


def _patched(id_: str):
    if id_ in _GENERATED:
        return _GENERATED[id_]
    return _orig_get_preset(id_)


def install():
    _presets_mod.get_preset = _patched
    _gm.get_preset = _patched


def register(p: PresetSpec):
    _GENERATED[p.id] = p


def generate_all_builds(seed: int = 42) -> List[str]:
    """Genera tutte 7 × 6 × 3 = 126 build. Registra + ritorna ID."""
    ARCHETYPES = list(ARCHETYPE_SKILLS.keys())
    BUDGETS = [1000, 2000, 3000, 4000, 5000, 6000, 7000]
    VARIANT_NAMES = list(VARIANTS.keys())
    ids = []
    for arch in ARCHETYPES:
        for budget in BUDGETS:
            for variant in VARIANT_NAMES:
                s = seed + hash((arch, budget, variant)) % 100000
                p = make_build_preset(arch, budget, variant, s)
                register(p)
                ids.append(p.id)
    return ids


def build_team_pool(team_sizes: List[int], extra_builds: List[str],
                    include_standard: bool = True, rng_seed: int = 42,
                    n_per_size: int = 100) -> List[List[str]]:
    """Pool teams per training: mix di build random per ogni team_size.

    Args:
        extra_builds: lista ID delle build custom generate
        include_standard: se True include anche i 7 preset standard
        n_per_size: numero di team random per ogni team_size
    """
    STANDARD = list(ARCHETYPE_SKILLS.keys())  # 7 preset standard
    all_options = list(extra_builds)
    if include_standard:
        all_options.extend(STANDARD)
    rng = random.Random(rng_seed)
    pool = []
    for ts in team_sizes:
        for _ in range(n_per_size):
            team = [rng.choice(all_options) for _ in range(ts)]
            pool.append(team)
        # mirror dei standard (per non perdere il vecchio)
        if include_standard:
            for s in STANDARD:
                pool.append([s] * ts)
    return pool


if __name__ == "__main__":
    install()
    ids = generate_all_builds(seed=42)
    print(f"Generated {len(ids)} build custom (7 archetypes × 7 budgets × 3 variants)")
    print(f"\nSample 10 builds:")
    for pid in ids[:10]:
        p = _patched(pid)
        skill_cost = sum(s.cost for s in p.skills)
        total = 1000 + skill_cost
        print(f"  {p.id:<55}  base+skill={total}, n_skills={len(p.skills)}")

    print(f"\n=== Detail di esempio: spadaccino aggressive b5000 ===")
    p = next(_patched(pid) for pid in ids if 'spadaccino' in pid and '5000' in pid and 'aggressive' in pid)
    for s in p.skills:
        print(f"  {s.modifier} L{s.level}  ({s.azione or ''}/{s.classe_oggetto or ''}/{s.abilita or ''})  cost={s.cost}")
    print(f"  Total skill cost: {sum(s.cost for s in p.skills)}")
