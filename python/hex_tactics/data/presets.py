"""Preset PG predefiniti — port di src/data/presets.ts.

3 archetipi bilanciati ~2000 exp post-D-046.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from hex_tactics.core.hex import Axial
from hex_tactics.entities.skill import AcquiredSkill
from hex_tactics.entities.unit import FactionId, Unit, create_baseline_unit


@dataclass(frozen=True)
class PresetSkillSpec:
    """AcquiredSkill senza ID (assegnato in `unit_from_preset`)."""

    modifier: str
    level: int
    cost: int
    abilita: Optional[str] = None
    azione: Optional[str] = None
    classe_oggetto: Optional[str] = None
    oggetto_specifico: Optional[str] = None


@dataclass(frozen=True)
class PresetSpec:
    id: str
    name: str
    description: str
    weapon: Optional[str]
    offhand: Optional[str]
    armor: Optional[str]
    skills: tuple[PresetSkillSpec, ...]
    # 2026-05-05: inventario armi da lancio + backup
    thrown_inventory: tuple[str, ...] = ()
    backup_weapon: Optional[str] = None


def unit_from_preset(
    spec: PresetSpec,
    faction: FactionId,
    position: Axial,
    custom_name: Optional[str] = None,
) -> Unit:
    """Crea un Unit dato un PresetSpec, fazione e posizione."""
    u = create_baseline_unit(
        id=f"{faction}-{spec.id}",
        name=custom_name if custom_name is not None else spec.name,
        faction=faction,
        position=position,
    )
    u.weapon = spec.weapon
    u.offhand = spec.offhand
    u.armor = spec.armor
    u.thrown_inventory = list(spec.thrown_inventory)
    u.backup_weapon = spec.backup_weapon
    u.skills = [
        AcquiredSkill(
            id=f"{u.id}-skill-{i}",
            modifier=s.modifier,  # type: ignore[arg-type]
            level=s.level,
            cost=s.cost,
            abilita=s.abilita,  # type: ignore[arg-type]
            azione=s.azione,  # type: ignore[arg-type]
            classe_oggetto=s.classe_oggetto,  # type: ignore[arg-type]
            oggetto_specifico=s.oggetto_specifico,
        )
        for i, s in enumerate(spec.skills)
    ]
    u.preset_id = spec.id
    return u


PRESETS: tuple[PresetSpec, ...] = (
    PresetSpec(
        id="spadaccino",
        name="Spadaccino",
        description=(
            "Spada lunga a 2 mani + armatura media (no scudo). Build offensiva-bilanciata "
            "(2000 exp, D-046): imp 0 con -3imp generico + -3imp [spade] + -3imp [armature]; "
            "+2 tiro [attaccare/spade], +1 tiro [slancio/agilità]."
        ),
        weapon="spada_lunga",
        offhand=None,
        armor="armatura_media",
        skills=(
            PresetSkillSpec(modifier="-1impedimento", level=3, cost=700),
            PresetSkillSpec(modifier="-1impedimento", level=3, classe_oggetto="spade", cost=350),
            PresetSkillSpec(modifier="-1impedimento", level=3, classe_oggetto="armature", cost=350),
            PresetSkillSpec(
                modifier="+1tiro", level=2, azione="attaccare", classe_oggetto="spade", cost=450
            ),
            PresetSkillSpec(
                modifier="+1tiro", level=1, azione="slancio", abilita="agilità", cost=150
            ),
            # Total 2000 ✓
        ),
    ),
    PresetSpec(
        id="arciere",
        name="Arciere",
        description=(
            "Arco lungo + pugnale (offhand, para) + armatura leggera. Specializzato distanza "
            "(2000 exp, D-046): -3imp + -3imp [archi] azzerano; +2 tiro [attaccare/archi], "
            "+1 tiro [slancio/agilità], +1 dadomax [slancio/agilità]."
        ),
        weapon="arco_lungo",
        offhand="pugnale",
        armor="armatura_leggera",
        skills=(
            PresetSkillSpec(modifier="-1impedimento", level=3, cost=700),
            PresetSkillSpec(modifier="-1impedimento", level=3, classe_oggetto="archi", cost=350),
            PresetSkillSpec(
                modifier="+1tiro", level=2, azione="attaccare", classe_oggetto="archi", cost=450
            ),
            PresetSkillSpec(
                modifier="+1tiro", level=1, azione="slancio", abilita="agilità", cost=150
            ),
            PresetSkillSpec(
                modifier="+1dadomax", level=1, azione="slancio", abilita="agilità", cost=300
            ),
            # Total 1950 (50 avanzati)
        ),
    ),
    PresetSpec(
        id="tank",
        name="Tank",
        description=(
            "Mazza + scudo medio + armatura media. Specialista parata + slancio "
            "(2000 exp, D-046): -3imp generico + -3imp [scudi] + -3imp [armature] azzerano; "
            "+1 tiro [parare/scudi], +1 tiro [slancio/agilità], +1 dadomax [slancio/agilità]."
        ),
        weapon="mazza",
        offhand="scudo_medio",
        armor="armatura_media",
        skills=(
            PresetSkillSpec(modifier="-1impedimento", level=3, cost=700),
            PresetSkillSpec(modifier="-1impedimento", level=3, classe_oggetto="scudi", cost=350),
            PresetSkillSpec(modifier="-1impedimento", level=3, classe_oggetto="armature", cost=350),
            PresetSkillSpec(
                modifier="+1tiro", level=1, azione="parare", classe_oggetto="scudi", cost=150
            ),
            PresetSkillSpec(
                modifier="+1tiro", level=1, azione="slancio", abilita="agilità", cost=150
            ),
            PresetSkillSpec(
                modifier="+1dadomax", level=1, azione="slancio", abilita="agilità", cost=300
            ),
            # Total 2000 ✓
        ),
    ),
    # ─────── Sprint 3 (2026-05-15): preset aggiuntivi per varietà training MAPPO
    # Portati dai TS presets.ts (linee 134-206) per coprire tutto il roster TS.
    PresetSpec(
        id="lanciere",
        name="Lanciere",
        description="Lancia 2m + scudo piccolo + armatura media. Reach 4 (zona controllo) + lancio 2 hex.",
        weapon="lancia_2m",
        offhand="scudo_piccolo",
        armor="armatura_media",
        thrown_inventory=("lancia_2m", "lancia_2m"),
        backup_weapon="spada",
        skills=(
            PresetSkillSpec(modifier="-1impedimento", level=3, cost=700),
            PresetSkillSpec(modifier="-1impedimento", level=3, classe_oggetto="armature", cost=350),
            PresetSkillSpec(modifier="-1impedimento", level=3, classe_oggetto="scudi", cost=350),
            PresetSkillSpec(modifier="+1tiro", level=2, azione="attaccare", classe_oggetto="lance", cost=450),
            PresetSkillSpec(modifier="+1tiro", level=1, azione="slancio", abilita="agilità", cost=150),
            # Total 2000 ✓
        ),
    ),
    PresetSpec(
        id="giavellottiere",
        name="Giavellottiere",
        description="Giavellotto + scudo piccolo + armor media + 3 giav throw + spada backup. Lancio 3 hex.",
        weapon="giavellotto",
        offhand="scudo_piccolo",
        armor="armatura_media",
        thrown_inventory=("giavellotto", "giavellotto", "giavellotto"),
        backup_weapon="spada",
        skills=(
            PresetSkillSpec(modifier="-1impedimento", level=3, cost=700),
            PresetSkillSpec(modifier="-1impedimento", level=3, classe_oggetto="armature", cost=350),
            PresetSkillSpec(modifier="-1impedimento", level=3, classe_oggetto="scudi", cost=350),
            PresetSkillSpec(modifier="+1tiro", level=2, azione="attaccare", classe_oggetto="giavellotti", cost=450),
            PresetSkillSpec(modifier="+1tiro", level=1, azione="slancio", abilita="agilità", cost=150),
            # Total 2000 ✓
        ),
    ),
    PresetSpec(
        id="ascia1h_lanciatore",
        name="Ascia 1h lanciatore",
        description="Ascia 1h + scudo piccolo + armor media + 2 ascie throw + spada backup. Lancio 1 hex.",
        weapon="ascia_1h",
        offhand="scudo_piccolo",
        armor="armatura_media",
        thrown_inventory=("ascia_1h", "ascia_1h"),
        backup_weapon="spada",
        skills=(
            PresetSkillSpec(modifier="-1impedimento", level=3, cost=700),
            PresetSkillSpec(modifier="-1impedimento", level=3, classe_oggetto="armature", cost=350),
            PresetSkillSpec(modifier="+1tiro", level=2, azione="attaccare", classe_oggetto="asce", cost=450),
            PresetSkillSpec(modifier="+1tiro", level=1, azione="slancio", abilita="agilità", cost=150),
            PresetSkillSpec(modifier="+1dadomax", level=1, azione="slancio", abilita="agilità", cost=300),
            # Total 1950 (50 avanzati)
        ),
    ),
    PresetSpec(
        id="balestriere",
        name="Balestriere",
        description="Balestra + pugnale offhand + armor leggera. Reload 7 turni: un colpo poi setup lungo.",
        weapon="balestra",
        offhand="pugnale",
        armor="armatura_leggera",
        skills=(
            PresetSkillSpec(modifier="-1impedimento", level=3, cost=700),
            PresetSkillSpec(modifier="+1tiro", level=2, azione="attaccare", classe_oggetto="balestre", cost=450),
            PresetSkillSpec(modifier="+1tiro", level=2, azione="slancio", abilita="agilità", cost=300),
            PresetSkillSpec(modifier="+1dadomax", level=1, azione="slancio", abilita="agilità", cost=300),
            # Total 1750 (250 avanzati — preset semplice, exp non saturo)
        ),
    ),
)


# Extra builds dynamically loaded from JSON pointed by env var HT_EXTRA_BUILDS_JSON.
# Per uso in training MAPPO subprocess fork-safe: env vars sono ereditate.
_EXTRA_BUILDS_CACHE: Optional[dict[str, PresetSpec]] = None


def _load_extra_builds() -> dict[str, PresetSpec]:
    global _EXTRA_BUILDS_CACHE
    if _EXTRA_BUILDS_CACHE is not None:
        return _EXTRA_BUILDS_CACHE
    import os, json
    path = os.environ.get("HT_EXTRA_BUILDS_JSON")
    out: dict[str, PresetSpec] = {}
    if path and os.path.isfile(path):
        with open(path) as f:
            data = json.load(f)
        for entry in data:
            skills = tuple(PresetSkillSpec(**s) for s in entry.get("skills", []))
            out[entry["id"]] = PresetSpec(
                id=entry["id"], name=entry["name"], description=entry["description"],
                weapon=entry.get("weapon"), offhand=entry.get("offhand"),
                armor=entry.get("armor"),
                thrown_inventory=tuple(entry.get("thrown_inventory", [])),
                backup_weapon=entry.get("backup_weapon"),
                skills=skills,
            )
    _EXTRA_BUILDS_CACHE = out
    return out


def get_preset(id_: str) -> Optional[PresetSpec]:
    # Lookup nel registry esteso (file JSON via env var)
    extras = _load_extra_builds()
    if id_ in extras:
        return extras[id_]
    for p in PRESETS:
        if p.id == id_:
            return p
    return None


__all__ = ["PresetSpec", "PresetSkillSpec", "PRESETS", "unit_from_preset", "get_preset"]
