"""Preset extra per overnight test 2026-05-15.

Ladder per ogni archetipo:
- _lite: equipment basic + 0 skill → COSTO TOTALE 1000 (solo costo base PG)
- _med (preset standard, NON definito qui): 2000 exp
- _high: preset standard + ~2000 skill → COSTO TOTALE 3000
- _elite: preset standard + ~4000 skill → COSTO TOTALE 5000

Dove COSTO TOTALE = 1000 (base "essere in campo") + skill_exp_spent.

Si monkey-patcha get_preset() per esporre questi nuovi ID.
"""
from __future__ import annotations
from hex_tactics.data.presets import PresetSpec, PresetSkillSpec, get_preset as _orig_get_preset
import hex_tactics.data.presets as _presets_mod
import cfr.skirmish_game_model as _gm

# ─────────────────────────────────────────────────────────────────
# LITE — equipment basic, niente skill (1000 exp totali)
# ─────────────────────────────────────────────────────────────────
LITE_PRESETS = (
    PresetSpec(
        id="spadaccino_lite",
        name="Spadaccino lite",
        description="Spada base, no armor, no skill.",
        weapon="spada", offhand=None, armor=None,
        skills=(),
    ),
    PresetSpec(
        id="arciere_lite",
        name="Arciere lite",
        description="Arco corto + pugnale offhand, no armor, no skill.",
        weapon="arco_corto", offhand="pugnale", armor=None,
        skills=(),
    ),
    PresetSpec(
        id="tank_lite",
        name="Tank lite",
        description="Mazza + scudo piccolo, no armor, no skill.",
        weapon="mazza", offhand="scudo_piccolo", armor=None,
        skills=(),
    ),
    PresetSpec(
        id="lanciere_lite",
        name="Lanciere lite",
        description="Lancia 2m, no scudo, no armor, no skill.",
        weapon="lancia_2m", offhand=None, armor=None,
        thrown_inventory=("lancia_2m",), backup_weapon="spada",
        skills=(),
    ),
    PresetSpec(
        id="giavellottiere_lite",
        name="Giavellottiere lite",
        description="Giavellotto + 2 throw + spada backup, no armor, no skill.",
        weapon="giavellotto", offhand=None, armor=None,
        thrown_inventory=("giavellotto", "giavellotto"), backup_weapon="spada",
        skills=(),
    ),
    PresetSpec(
        id="ascia1h_lanciatore_lite",
        name="Ascia 1h lite",
        description="Ascia 1h + 1 throw + spada backup, no armor, no skill.",
        weapon="ascia_1h", offhand=None, armor=None,
        thrown_inventory=("ascia_1h",), backup_weapon="spada",
        skills=(),
    ),
    PresetSpec(
        id="balestriere_lite",
        name="Balestriere lite",
        description="Balestra + pugnale offhand, no armor, no skill.",
        weapon="balestra", offhand="pugnale", armor=None,
        skills=(),
    ),
)

# ─────────────────────────────────────────────────────────────────
# HIGH — preset standard + ~2000 exp skill (3000 exp totali)
# Estende il preset esistente con skill aggiuntive.
# ─────────────────────────────────────────────────────────────────
def _extend(base: PresetSpec, new_id: str, new_name: str, extra_skills: tuple, descr: str) -> PresetSpec:
    return PresetSpec(
        id=new_id, name=new_name, description=descr,
        weapon=base.weapon, offhand=base.offhand, armor=base.armor,
        thrown_inventory=base.thrown_inventory, backup_weapon=base.backup_weapon,
        skills=base.skills + extra_skills,
    )

# Skill add per HIGH (~2000 exp)
HIGH_SKILLS_OFFENSIVE = (
    PresetSkillSpec(modifier="+1dado", level=1, azione="attaccare", classe_oggetto="spade", cost=1800),
    PresetSkillSpec(modifier="+1tiro", level=1, azione="parare", cost=200),
)
HIGH_SKILLS_RANGED = (
    PresetSkillSpec(modifier="+1dado", level=1, azione="attaccare", classe_oggetto="archi", cost=1800),
    PresetSkillSpec(modifier="-1impedimento", level=2, cost=200),
)
HIGH_SKILLS_TANK = (
    PresetSkillSpec(modifier="+1tiro", level=2, azione="parare", classe_oggetto="scudi", cost=300),
    PresetSkillSpec(modifier="+1dado", level=1, azione="attaccare", classe_oggetto="mazze", cost=1500),
    PresetSkillSpec(modifier="-1impedimento", level=2, cost=200),
)
HIGH_SKILLS_LANCIERE = (
    PresetSkillSpec(modifier="+1dado", level=1, azione="attaccare", classe_oggetto="lance", cost=1800),
    PresetSkillSpec(modifier="-1impedimento", level=2, cost=200),
)
HIGH_SKILLS_GIAVEL = (
    PresetSkillSpec(modifier="+1tiro", level=2, azione="attaccare", classe_oggetto="giavellotti", cost=400),
    PresetSkillSpec(modifier="+1dado", level=1, azione="attaccare", classe_oggetto="giavellotti", cost=1500),
    PresetSkillSpec(modifier="-1impedimento", level=1, cost=100),
)
HIGH_SKILLS_ASCIA = (
    PresetSkillSpec(modifier="+1tiro", level=2, azione="attaccare", classe_oggetto="asce", cost=400),
    PresetSkillSpec(modifier="+1dado", level=1, azione="attaccare", classe_oggetto="asce", cost=1500),
    PresetSkillSpec(modifier="-1impedimento", level=1, cost=100),
)
HIGH_SKILLS_BALESTRIERE = (
    PresetSkillSpec(modifier="+1tiro", level=3, azione="attaccare", classe_oggetto="balestre", cost=600),
    PresetSkillSpec(modifier="+1dado", level=1, azione="attaccare", classe_oggetto="balestre", cost=1400),
    PresetSkillSpec(modifier="-1impedimento", level=1, cost=200),  # preset bilanciato
)

# Skill add per ELITE (~4000 exp totali extra vs MED)
# = HIGH (~2000) + altri ~2000
ELITE_EXTRA_OFFENSIVE = HIGH_SKILLS_OFFENSIVE + (
    PresetSkillSpec(modifier="+1tiro", level=2, azione="attaccare", classe_oggetto="spade", cost=600),
    PresetSkillSpec(modifier="+1dadomax", level=1, azione="slancio", abilita="agilità", cost=300),
    PresetSkillSpec(modifier="+1tiro", level=3, azione="schivare", cost=900),
    PresetSkillSpec(modifier="-1impedimento", level=2, cost=200),
)
ELITE_EXTRA_RANGED = HIGH_SKILLS_RANGED + (
    PresetSkillSpec(modifier="+1tiro", level=3, azione="attaccare", classe_oggetto="archi", cost=900),
    PresetSkillSpec(modifier="+1dadomax", level=1, azione="slancio", abilita="agilità", cost=300),
    PresetSkillSpec(modifier="+1tiro", level=2, azione="slancio", cost=600),
    PresetSkillSpec(modifier="-1impedimento", level=2, cost=200),
)
ELITE_EXTRA_TANK = HIGH_SKILLS_TANK + (
    PresetSkillSpec(modifier="+1dado", level=1, azione="parare", classe_oggetto="scudi", cost=1500),
    PresetSkillSpec(modifier="+1tiro", level=2, azione="attaccare", classe_oggetto="mazze", cost=600),
)
ELITE_EXTRA_LANCIERE = HIGH_SKILLS_LANCIERE + (
    PresetSkillSpec(modifier="+1tiro", level=3, azione="attaccare", classe_oggetto="lance", cost=900),
    PresetSkillSpec(modifier="+1dadomax", level=1, azione="slancio", abilita="agilità", cost=300),
    PresetSkillSpec(modifier="+1tiro", level=3, azione="parare", cost=600),
    PresetSkillSpec(modifier="-1impedimento", level=2, cost=200),
)
ELITE_EXTRA_GIAVEL = HIGH_SKILLS_GIAVEL + (
    PresetSkillSpec(modifier="+1tiro", level=3, azione="attaccare", classe_oggetto="giavellotti", cost=900),
    PresetSkillSpec(modifier="+1dadomax", level=1, azione="slancio", abilita="agilità", cost=300),
    PresetSkillSpec(modifier="+1tiro", level=2, azione="schivare", cost=600),
    PresetSkillSpec(modifier="-1impedimento", level=2, cost=200),
)
ELITE_EXTRA_ASCIA = HIGH_SKILLS_ASCIA + (
    PresetSkillSpec(modifier="+1tiro", level=3, azione="attaccare", classe_oggetto="asce", cost=900),
    PresetSkillSpec(modifier="+1dadomax", level=1, azione="slancio", abilita="agilità", cost=300),
    PresetSkillSpec(modifier="+1tiro", level=2, azione="schivare", cost=600),
    PresetSkillSpec(modifier="-1impedimento", level=2, cost=200),
)
ELITE_EXTRA_BALESTRIERE = HIGH_SKILLS_BALESTRIERE + (
    PresetSkillSpec(modifier="+1tiro", level=3, azione="attaccare", classe_oggetto="balestre", cost=900),
    PresetSkillSpec(modifier="+1dadomax", level=2, azione="slancio", abilita="agilità", cost=600),
    PresetSkillSpec(modifier="+1tiro", level=3, azione="schivare", cost=900),
)

def _build_extras() -> dict:
    """Costruisce dict di tutti i preset extra."""
    extras = {p.id: p for p in LITE_PRESETS}

    # HIGH: estende preset standard
    archetype_high_skills = {
        "spadaccino": HIGH_SKILLS_OFFENSIVE,
        "arciere": HIGH_SKILLS_RANGED,
        "tank": HIGH_SKILLS_TANK,
        "lanciere": HIGH_SKILLS_LANCIERE,
        "giavellottiere": HIGH_SKILLS_GIAVEL,
        "ascia1h_lanciatore": HIGH_SKILLS_ASCIA,
        "balestriere": HIGH_SKILLS_BALESTRIERE,
    }
    archetype_elite_skills = {
        "spadaccino": ELITE_EXTRA_OFFENSIVE,
        "arciere": ELITE_EXTRA_RANGED,
        "tank": ELITE_EXTRA_TANK,
        "lanciere": ELITE_EXTRA_LANCIERE,
        "giavellottiere": ELITE_EXTRA_GIAVEL,
        "ascia1h_lanciatore": ELITE_EXTRA_ASCIA,
        "balestriere": ELITE_EXTRA_BALESTRIERE,
    }
    for arch, hs in archetype_high_skills.items():
        base = _orig_get_preset(arch)
        if base is None: continue
        new_id = f"{arch}_high"
        extras[new_id] = _extend(base, new_id, f"{base.name} High", hs,
                                  f"{base.description} +HIGH skills (~3000 exp tot).")
    for arch, es in archetype_elite_skills.items():
        base = _orig_get_preset(arch)
        if base is None: continue
        new_id = f"{arch}_elite"
        extras[new_id] = _extend(base, new_id, f"{base.name} Elite", es,
                                  f"{base.description} +ELITE skills (~5000 exp tot).")
    return extras


EXTRA_PRESETS = _build_extras()

def patched_get_preset(id_: str):
    if id_ in EXTRA_PRESETS:
        return EXTRA_PRESETS[id_]
    return _orig_get_preset(id_)

def install():
    """Monkey-patch get_preset in tutti i moduli che lo importano."""
    _presets_mod.get_preset = patched_get_preset
    _gm.get_preset = patched_get_preset


def preset_cost(pid: str) -> int:
    """Costo TOTALE del preset (1000 base + sum(skill.cost))."""
    p = patched_get_preset(pid)
    if p is None: return 0
    skill_cost = sum(s.cost for s in p.skills)
    return 1000 + skill_cost


def tier_of(pid: str) -> str:
    if pid.endswith("_lite"): return "lite"
    if pid.endswith("_high"): return "high"
    if pid.endswith("_elite"): return "elite"
    return "med"


# Lista archetipi
ARCHETYPES = ["spadaccino", "arciere", "tank", "lanciere", "giavellottiere", "ascia1h_lanciatore", "balestriere"]


if __name__ == "__main__":
    install()
    print(f"Installed {len(EXTRA_PRESETS)} extra presets.")
    print(f"\n{'Archetype':<25} {'lite':>8} {'med':>8} {'high':>8} {'elite':>8}")
    for arch in ARCHETYPES:
        row = []
        for tier in ["lite", "med", "high", "elite"]:
            if tier == "med":
                cost = preset_cost(arch)
            else:
                cost = preset_cost(f"{arch}_{tier}")
            row.append(f"{cost}")
        print(f"  {arch:<23} " + " ".join(f"{r:>8}" for r in row))
