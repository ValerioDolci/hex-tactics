"""
Observation v3 — team-aware (Sprint 3, Phase 3.1).

Estende V2 (153 features, 1v1-only) con:
  - **Rimosse**: G8 history (60 features zero-padded mai usate)
  - **Aggiunte**: G11 team_self (8) + G12 team_opp (8) + G13 pos_in_team (6) + G14 skirmish_meta (3) = 25 nuove

Layout V3 (118 obs features):
  G1  self_stats              (5)   ← V2 invariato
  G2  enemy_stats main threat (5)   ← V2 invariato
  G3  equip_self              (21)  ← V2 invariato
  G4  equip_enemy main threat (21)  ← V2 invariato
  G5  skills_self_derived     (7)   ← V2 invariato
  G6  position vs main threat (4)   ← V2 invariato
  G7  phase_meta              (14)  ← V2 invariato
  G9  bid_context             (12)  ← V2 invariato
  G10 fase1_context           (4)   ← V2 invariato
  G11 team_self               (8)   NEW
  G12 team_opp                (8)   NEW
  G13 pos_in_team             (6)   NEW
  G14 skirmish_meta           (3)   NEW

Totale: 5+5+21+21+7+4+14+12+4 + 8+8+6+3 = 118

Decisioni di design (vedi OBS_V3_DESIGN.md, Valerio 2026-05-15):
  D1: am_anchor_tank = equip-based (armor=pesante OR offhand=scudo_pesante)
  D2: am_main_dps = hardcoded list (mazza, ascia_2h, balestra)
  D3: team aggregates includono unit a slancio 0 (importanti per scudo passivo + reach)

Backward compat:
  In 1v1 (N=1), G11/G12 valori = self/enemy single. is_skirmish=0 → AI può switch.

Riferimento: python/hex_tactics/ai/obs_features_v2.py (G1-G10) e SPRINT3_PLAN.md
"""

from __future__ import annotations

from typing import List, Literal, Optional, Tuple

import numpy as np

from hex_tactics.core.hex import base_distance
from hex_tactics.core.state import GameState
from hex_tactics.entities.unit import Unit
from hex_tactics.data.weapons import get_weapon

# Riusa helper V2 (mantenuti come building blocks)
from hex_tactics.ai.obs_features_v2 import (
    _self_stats,
    _enemy_stats,
    _equip_one_hot,
    _skills_derived,
    _position,
    _phase_meta,
    _bid_context,
    _fase1_context,
    N_SELF, N_ENEMY, N_EQUIP, N_SKILLS_DERIVED,
    N_POSITION, N_PHASE_META, N_BID_CONTEXT, N_FASE1_CONTEXT,
)


# ─────────────────────────────────────────────────────────────────────────
# Layout V3
# ─────────────────────────────────────────────────────────────────────────

N_TEAM_SELF = 8
N_TEAM_OPP = 8
N_POS_IN_TEAM = 6
N_SKIRMISH_META = 3

# 93 features V2 ridotte (no history) + 25 NEW
N_FEATURES_V2_KEPT = (
    N_SELF + N_ENEMY + 2 * N_EQUIP + N_SKILLS_DERIVED +
    N_POSITION + N_PHASE_META + N_BID_CONTEXT + N_FASE1_CONTEXT
)
# = 5+5+42+7+4+14+12+4 = 93

N_FEATURES_TOTAL_V3 = (
    N_FEATURES_V2_KEPT +
    N_TEAM_SELF + N_TEAM_OPP + N_POS_IN_TEAM + N_SKIRMISH_META
)
# = 93 + 25 = 118


# ─────────────────────────────────────────────────────────────────────────
# Constants per pos_in_team flags (D2 hardcoded)
# ─────────────────────────────────────────────────────────────────────────

# D1 — anchor_tank: armor pesante OR offhand=scudo pesante (equip-based, stabile durante partita)
ANCHOR_ARMOR_IDS = {"armatura_pesante"}
ANCHOR_SHIELD_IDS = {"scudo_pesante"}

# D2 — main_dps: armi alta-damage (hardcoded). Dare priorità a mazza/ascia_2h/balestra
# perché hanno colpi single-shot devastanti che decidono i duelli.
MAIN_DPS_WEAPON_IDS = {"mazza", "ascia_2h", "balestra"}

# Normalizzazioni (max teorici per stabilità)
MAX_TEAM_SIZE = 10  # cap design (skirmish 10v10)
MAX_HP_PER_UNIT = 20
MAX_SLANCIO = 30
MAX_IMPETO = 30
MAP_MAX_DIST = 20
MELEE_REACH = 1  # hex


# ─────────────────────────────────────────────────────────────────────────
# G11/G12 team aggregates
# ─────────────────────────────────────────────────────────────────────────

def _alive_units_by_faction(state: GameState, faction: str) -> List[Unit]:
    """Tutte le unit alive di una faction. Mantenute in ordine deterministico
    (per id) per stabilità (es. tie-breaking nei rank)."""
    units = [u for u in state.units.values() if u.faction == faction and u.alive]
    units.sort(key=lambda u: u.id)
    return units


def _min_dist_to_team(unit: Unit, opp_team: List[Unit]) -> float:
    """Distanza esagonale minima da `unit` a una unit del team opp (alive)."""
    if not opp_team:
        return MAP_MAX_DIST
    return min(base_distance(unit.position, u.position) for u in opp_team)


def _team_aggregates(state: GameState, faction: str, opp_faction: str) -> List[float]:
    """G11/G12: 8 features aggregate per la faction.

    D3: include TUTTE le unit alive (anche slancio=0) — sono ancora attori
    influenti (scudo passivo, reach, occupazione hex).
    """
    team = _alive_units_by_faction(state, faction)
    opp_team = _alive_units_by_faction(state, opp_faction)

    if not team:
        return [0.0] * N_TEAM_SELF

    n = len(team)
    hp_total = sum(u.hp for u in team)
    hp_max_total = sum(u.hp_max for u in team)
    slancio_total = sum(u.slancio for u in team)
    impeto_total = sum(u.impeto for u in team)
    dist_avg = (sum(_min_dist_to_team(u, opp_team) for u in team) / n) if opp_team else MAP_MAX_DIST

    n_in_melee_threat = 0
    for u in team:
        for o in opp_team:
            if base_distance(u.position, o.position) <= MELEE_REACH:
                n_in_melee_threat += 1
                break  # conta una volta per unit self anche se più nemici adiacenti

    n_loaded = sum(1 for u in team if u.weapon_loaded)

    return [
        n / MAX_TEAM_SIZE,
        (hp_total / n) / MAX_HP_PER_UNIT,
        hp_total / hp_max_total if hp_max_total > 0 else 0.0,
        (slancio_total / n) / MAX_SLANCIO,
        (impeto_total / n) / MAX_IMPETO,
        dist_avg / MAP_MAX_DIST,
        n_in_melee_threat / MAX_TEAM_SIZE,
        n_loaded / MAX_TEAM_SIZE,
    ]


# ─────────────────────────────────────────────────────────────────────────
# G13 pos_in_team (rank/flag tattici sull'unit corrente)
# ─────────────────────────────────────────────────────────────────────────

def _is_anchor_tank(unit: Unit) -> bool:
    """D1: equip-based. Vero se ha armor pesante o scudo pesante."""
    if unit.armor in ANCHOR_ARMOR_IDS:
        return True
    if unit.offhand in ANCHOR_SHIELD_IDS:
        return True
    return False


def _is_main_dps(unit: Unit) -> bool:
    """D2: hardcoded list di armi high-damage."""
    return unit.weapon in MAIN_DPS_WEAPON_IDS


def _pos_in_team(state: GameState, me: Optional[Unit], opp_team: List[Unit]) -> List[float]:
    """G13: 6 features sulla posizione tattica di `me` nel proprio team."""
    if me is None or not me.alive:
        return [0.0] * N_POS_IN_TEAM

    team = _alive_units_by_faction(state, me.faction)
    if me not in team:
        # Edge case: me non alive (incoerenza), tratta come solo unit
        team = [me]

    if len(team) == 1:
        # 1v1 (o ultimo sopravvissuto): tutti i flag = self trivialmente
        am_anchor = 1.0 if _is_anchor_tank(me) else 0.0
        am_dps = 1.0 if _is_main_dps(me) else 0.0
        return [1.0, 1.0, 1.0, am_anchor, am_dps, 0.5]  # rank_hp = 0.5 (mid)

    # Min/max HP nel team
    hp_min = min(u.hp for u in team)
    hp_max = max(u.hp for u in team)

    am_most_injured = 1.0 if me.hp == hp_min else 0.0
    am_most_fresh = 1.0 if me.hp == hp_max else 0.0

    # Closest enemy: rispetto a tutto il team
    if opp_team:
        my_dist = _min_dist_to_team(me, opp_team)
        team_min_dist = min(_min_dist_to_team(u, opp_team) for u in team)
        am_closest = 1.0 if my_dist == team_min_dist else 0.0
    else:
        am_closest = 0.0

    am_anchor = 1.0 if _is_anchor_tank(me) else 0.0
    am_dps = 1.0 if _is_main_dps(me) else 0.0

    # rank_hp_norm: posizione in classifica HP (0=più ferito, 1=più sano)
    sorted_hp = sorted([u.hp for u in team])  # asc
    # Trova rank di me.hp nell'ordinamento
    rank = sorted_hp.index(me.hp)  # 0..n-1
    rank_norm = rank / (len(team) - 1) if len(team) > 1 else 0.5

    return [am_most_injured, am_most_fresh, am_closest, am_anchor, am_dps, rank_norm]


# ─────────────────────────────────────────────────────────────────────────
# G14 skirmish meta
# ─────────────────────────────────────────────────────────────────────────

def _skirmish_meta(state: GameState, agent_faction: str) -> List[float]:
    """G14: 3 features di contesto skirmish."""
    opp_faction = "B" if agent_faction == "A" else "A"
    n_self = sum(1 for u in state.units.values() if u.faction == agent_faction and u.alive)
    n_opp = sum(1 for u in state.units.values() if u.faction == opp_faction and u.alive)
    is_skirmish = 1.0 if (n_self + n_opp) > 2 else 0.0  # >2 totali significa NvN
    return [
        is_skirmish,
        n_self / MAX_TEAM_SIZE,
        n_opp / MAX_TEAM_SIZE,
    ]


# ─────────────────────────────────────────────────────────────────────────
# Main entry point
# ─────────────────────────────────────────────────────────────────────────

def build_obs_v3(
    state: GameState,
    agent_faction: Literal["A", "B"],
    agent_unit_id: Optional[str] = None,
    agent_enemy_id: Optional[str] = None,
    *,
    enforce_simultaneous_privacy: bool = True,
) -> np.ndarray:
    """Costruisce obs V3 (118 features) per agent_faction.

    `agent_enemy_id`: se fornito, usato come "main threat" per G2/G4/G6 (NvN).
    Altrimenti fallback al primo nemico vivo (compat 1v1).
    """
    # Find self
    me: Optional[Unit] = None
    if agent_unit_id is not None:
        me = state.units.get(agent_unit_id)
    if me is None:
        for u in state.units.values():
            if u.faction == agent_faction:
                me = u
                break

    # Find main threat enemy
    enemy: Optional[Unit] = None
    other_fac = "B" if agent_faction == "A" else "A"
    if agent_enemy_id is not None:
        cand = state.units.get(agent_enemy_id)
        if cand and cand.faction == other_fac:
            enemy = cand
    if enemy is None:
        for u in state.units.values():
            if u.faction == other_fac and u.alive:
                enemy = u
                break

    # Opp team alive (per team aggregates + pos_in_team)
    opp_team = _alive_units_by_faction(state, other_fac)

    out: List[float] = []
    # G1-G7 (V2 invariato)
    out.extend(_self_stats(state, me))
    out.extend(_enemy_stats(enemy))
    out.extend(_equip_one_hot(me))
    out.extend(_equip_one_hot(enemy))
    out.extend(_skills_derived(me))
    out.extend(_position(state, me, enemy))
    out.extend(_phase_meta(state, agent_faction, enforce_simultaneous_privacy))
    # G9-G10 (V2 invariato, history skipped)
    out.extend(_bid_context(state, agent_faction))
    out.extend(_fase1_context(state, me, enemy))
    # G11-G14 NEW
    out.extend(_team_aggregates(state, agent_faction, other_fac))
    out.extend(_team_aggregates(state, other_fac, agent_faction))
    out.extend(_pos_in_team(state, me, opp_team))
    out.extend(_skirmish_meta(state, agent_faction))

    if len(out) != N_FEATURES_TOTAL_V3:
        raise RuntimeError(
            f"obs_v3 feature count mismatch: got {len(out)}, expected {N_FEATURES_TOTAL_V3}"
        )

    return np.asarray(out, dtype=np.float32)


__all__ = [
    "build_obs_v3",
    "N_FEATURES_TOTAL_V3",
    "N_TEAM_SELF",
    "N_TEAM_OPP",
    "N_POS_IN_TEAM",
    "N_SKIRMISH_META",
    "MAIN_DPS_WEAPON_IDS",
    "ANCHOR_ARMOR_IDS",
    "ANCHOR_SHIELD_IDS",
]
