"""
Observation v4 — outcome-based, generalizing on any build (Sprint 3, 2026-05-16).

Differenze chiave vs V3 (118 features):
  - Rimosso: equip_one_hot self (21) + equip_one_hot enemy (21) + skills_derived (7+7) + phase_meta non utilizzato
  - Aggiunto: outcome-based derivati per self e enemy (atk/parry/dodge/RD/imp/slancio/reach/range)
  - Aggiunto: posizione RELATIVA al main threat (no XY assoluto)
  - Aggiunto: enemy secondary roster, nearest ally, action_dice avversario, slancio_available_for_bid
  - Curriculum learning: parte da 1v1 preset-incrementale, scala a NvN poi asymmetric

Layout V4 (114 features):
  G1  self_dynamic              (4)   HP%, slancio, impeto, action_dice
  G2  self_combat_derived       (12)  atk/parry/dodge dadi+fix, RD, imp, slancio, reach, range
  G3  self_misc                 (5)   is_ranged, thrown, backup, reload, slancio_for_bid
  G4  enemy_main_dynamic        (4)   HP%, slancio, impeto, action_dice
  G5  enemy_main_combat         (12)  identico G2 per main threat
  G6  enemy_main_misc           (5)   identico G3
  G7  position_relative         (6)   dq, dr, dist, los_vis, in_melee, in_ranged
  G8  engagement                (4)   n_threats, n_attackable, n_allies_2hex, n_enemies_los
  G9  enemy_roster_secondary    (5)   min_hp, max_hp, hp_std, avg_dist, nearest_other_dist
  G10 team_self_aggregate       (8)   n_alive, sum_hp, avg_hp%, max_atk, total_RD, max_reach, has_ranged, avg_slancio
  G11 team_opp_aggregate        (8)   speculare
  G12 nearest_ally              (5)   distance, hp%, max_atk, is_ranged, is_alive
  G13 phase_meta                (14)  riuso da V2
  G14 bid_context               (12)  riuso da V2
  G15 combat_context            (5)   is_pending, dist, is_ranged, atk_dice, i_am_attacker
  G16 skirmish_meta             (5)   is_skirmish, ts_self, ts_opp, round_norm, ts_advantage

Totale: 4+12+5 + 4+12+5 + 6+4+5 + 8+8+5 + 14+12+5+5 = 114
"""
from __future__ import annotations
from typing import List, Optional
import numpy as np

from hex_tactics.core.hex import base_distance
from hex_tactics.core.state import GameState
from hex_tactics.entities.unit import Unit
from hex_tactics.data.weapons import get_weapon
from hex_tactics.data.armors import get_armor
from hex_tactics.data.shields import get_shield
from hex_tactics.core.stats import (
    get_impediment_total,
    count_forced_extra_dice, count_max_dice_extra, count_flat_bonuses,
    make_attack_context, make_parry_context, make_dodge_context, make_slancio_context,
)
from hex_tactics.ai.obs_features_v2 import (
    _phase_meta, _bid_context, N_PHASE_META, N_BID_CONTEXT,
)
try:
    from hex_tactics.core.combat_los import compute_los  # type: ignore
except Exception:
    compute_los = None  # fallback if module name differs


# ─────────────────────────────────────────────────────────────────────────
# Sizes per gruppo
# ─────────────────────────────────────────────────────────────────────────
N_SELF_DYNAMIC = 4
N_COMBAT_DERIVED = 12
N_MISC = 5
N_POSITION_REL = 6
N_ENGAGEMENT = 4
N_ENEMY_SECONDARY = 5
N_TEAM_AGGREGATE = 8
N_NEAREST_ALLY = 5
N_COMBAT_CONTEXT = 5
N_SKIRMISH_META = 5

N_FEATURES_TOTAL_V4 = (
    N_SELF_DYNAMIC + N_COMBAT_DERIVED + N_MISC +    # self: 4+12+5 = 21
    N_SELF_DYNAMIC + N_COMBAT_DERIVED + N_MISC +    # enemy main: 21
    N_POSITION_REL + N_ENGAGEMENT + N_ENEMY_SECONDARY +  # 6+4+5 = 15
    N_TEAM_AGGREGATE * 2 + N_NEAREST_ALLY +         # 8+8+5 = 21
    N_PHASE_META + N_BID_CONTEXT +                  # 14+12 = 26
    N_COMBAT_CONTEXT + N_SKIRMISH_META              # 5+5 = 10
)
# 21 + 21 + 15 + 21 + 26 + 10 = 114


# ─────────────────────────────────────────────────────────────────────────
# Helper: combat outcomes derivati da equip + skills
# ─────────────────────────────────────────────────────────────────────────

def _best_attack_outcome(unit: Optional[Unit]) -> tuple[int, int]:
    """Ritorna (atk_dice_max, atk_fixed_total) considerando il miglior attack mode
    della weapon + skill applicate + impedimento.

    atk_dice_max = base PG cap (2) + +1dadomax + +1dado (forced) + weapon dice variable + 2h bonus
    atk_fixed_total = base PG (2) + weapon fixed bonus (best mode) + skill +1tiro - impediment
    """
    if unit is None or not unit.weapon:
        return (0, 0)
    w = get_weapon(unit.weapon)
    if w is None:
        return (0, 0)
    # Best attack mode: max fixed_bonus + dice_variable contribution
    # For features, pick the mode with highest (fixed + dice*3.5) as "best avg"
    best_mode = max(w.attack_modes, key=lambda m: m.fixed_bonus + m.dice_variable * 3.5)
    # Context per skill matching
    stat = best_mode.stat if best_mode.stat in ("forza", "agilità") else None
    ctx = make_attack_context(w.id, w.category, stat)
    # Dadi: PG base 2 + (2h ? 1 : 0) + +1dadomax + +1dado + weapon dice
    pg_cap = 2 + (1 if best_mode.is_two_handed else 0)
    pg_cap += count_max_dice_extra(unit.skills, ctx)
    forced = count_forced_extra_dice(unit.skills, ctx)
    atk_dice = pg_cap + forced + best_mode.dice_variable
    # Fissa: 2 base + weapon fixed + skill flat - impedimento totale
    flat_bonus = count_flat_bonuses(unit.skills, ctx)
    imp = get_impediment_total(unit)
    atk_fixed = 2 + best_mode.fixed_bonus + flat_bonus - imp
    return (atk_dice, atk_fixed)


def _parry_outcome(unit: Optional[Unit]) -> tuple[int, int]:
    """Best parry option tra main weapon + offhand. Ritorna (dice, fixed)."""
    if unit is None:
        return (0, 0)
    candidates = []
    # Main weapon
    if unit.weapon:
        w = get_weapon(unit.weapon)
        if w and w.parry is not None:
            ctx = make_parry_context(w.id, w.category)
            flat = count_flat_bonuses(unit.skills, ctx)
            extra_max = count_max_dice_extra(unit.skills, ctx)
            forced = count_forced_extra_dice(unit.skills, ctx)
            candidates.append((
                2 + extra_max + forced + w.parry.dice,
                2 + w.parry.fixed + flat,
            ))
    # Offhand (può essere arma o scudo)
    if unit.offhand:
        w = get_weapon(unit.offhand)
        s = get_shield(unit.offhand)
        if w and w.parry is not None:
            ctx = make_parry_context(w.id, w.category)
            flat = count_flat_bonuses(unit.skills, ctx)
            extra_max = count_max_dice_extra(unit.skills, ctx)
            forced = count_forced_extra_dice(unit.skills, ctx)
            candidates.append((
                2 + extra_max + forced + w.parry.dice,
                2 + w.parry.fixed + flat,
            ))
        elif s:
            ctx = make_parry_context(s.id, s.category)
            flat = count_flat_bonuses(unit.skills, ctx)
            extra_max = count_max_dice_extra(unit.skills, ctx)
            forced = count_forced_extra_dice(unit.skills, ctx)
            candidates.append((
                2 + extra_max + forced + s.parry.dice,
                2 + s.parry.fixed + flat,
            ))
    if not candidates:
        return (0, 0)
    imp = get_impediment_total(unit)
    # Best by avg value
    best = max(candidates, key=lambda c: c[1] + c[0] * 3.5)
    return (best[0], best[1] - imp)


def _dodge_outcome(unit: Optional[Unit]) -> tuple[int, int]:
    """Schivata: 2 dadi PG base + skill + 2 fix base."""
    if unit is None:
        return (0, 0)
    ctx = make_dodge_context()
    extra_max = count_max_dice_extra(unit.skills, ctx)
    forced = count_forced_extra_dice(unit.skills, ctx)
    flat = count_flat_bonuses(unit.skills, ctx)
    imp = get_impediment_total(unit)
    return (2 + extra_max + forced, 2 + flat - imp)


def _slancio_outcome(unit: Optional[Unit]) -> tuple[int, int]:
    """Tiro slancio: 2 dadi PG base + skill + 2 fix base."""
    if unit is None:
        return (0, 0)
    ctx = make_slancio_context()
    extra_max = count_max_dice_extra(unit.skills, ctx)
    forced = count_forced_extra_dice(unit.skills, ctx)
    flat = count_flat_bonuses(unit.skills, ctx)
    return (2 + extra_max + forced, 2 + flat)


def _armor_rd(unit: Optional[Unit]) -> int:
    if unit is None or not unit.armor:
        return 0
    a = get_armor(unit.armor)
    return a.damage_reduction if a else 0


def _weapon_reach(unit: Optional[Unit]) -> int:
    if unit is None or not unit.weapon:
        return 0
    w = get_weapon(unit.weapon)
    if w is None or w.range is None:
        return 1  # default melee reach
    return w.range.reach or 1


def _weapon_ranged_distance(unit: Optional[Unit]) -> int:
    """Ranged distance se arma da tiro vera (archi/balestre), 0 altrimenti."""
    if unit is None or not unit.weapon:
        return 0
    w = get_weapon(unit.weapon)
    if w is None or w.range is None or w.range.reach is not None:
        return 0  # ha reach → è melee primario
    # Distance/throw fields (descrittivi). Per usabilità: il divisor controlla decadimento
    if w.range.distance:
        return w.range.distance * 2  # 1m → 2 esagoni
    if w.range.throw:
        return w.range.throw * 2
    return 0


def _is_ranged_only(unit: Optional[Unit]) -> bool:
    if unit is None or not unit.weapon:
        return False
    w = get_weapon(unit.weapon)
    if w is None or w.range is None:
        return False
    return w.range.reach is None and (w.range.distance is not None)


def _thrown_count(unit: Optional[Unit]) -> int:
    if unit is None:
        return 0
    return len(getattr(unit, 'thrown_inventory', []) or [])


def _has_backup(unit: Optional[Unit]) -> bool:
    if unit is None:
        return False
    return getattr(unit, 'backup_weapon', None) is not None


def _reload_status(unit: Optional[Unit]) -> int:
    """Per balestra: turni rimanenti di reload. 0 se carica/non-balestra."""
    if unit is None:
        return 0
    # Field reload_state nel game state — può non esserci, fallback 0
    return getattr(unit, 'reload_remaining', 0) or 0


# ─────────────────────────────────────────────────────────────────────────
# Group extractors
# ─────────────────────────────────────────────────────────────────────────

def _self_dynamic(unit: Optional[Unit]) -> List[float]:
    if unit is None:
        return [0.0] * N_SELF_DYNAMIC
    hp_pct = unit.hp / max(1, unit.hp_max)
    return [
        hp_pct,
        min(1.0, unit.slancio / 30.0),
        min(1.0, max(0.0, unit.impeto / 50.0)),
        min(1.0, unit.dadi_azione / 9.0),
    ]


def _combat_derived(unit: Optional[Unit]) -> List[float]:
    """12 features outcome-based."""
    atk_dice, atk_fix = _best_attack_outcome(unit)
    par_dice, par_fix = _parry_outcome(unit)
    dod_dice, dod_fix = _dodge_outcome(unit)
    sla_dice, sla_fix = _slancio_outcome(unit)
    rd = _armor_rd(unit)
    imp = get_impediment_total(unit) if unit else 0
    reach = _weapon_reach(unit)
    rng_d = _weapon_ranged_distance(unit)
    return [
        min(1.0, atk_dice / 6.0),    # max ~6 dice
        max(-1.0, min(1.0, atk_fix / 20.0)),
        min(1.0, par_dice / 4.0),
        max(-1.0, min(1.0, par_fix / 20.0)),
        min(1.0, dod_dice / 4.0),
        max(-1.0, min(1.0, dod_fix / 10.0)),
        min(1.0, rd / 15.0),
        min(1.0, imp / 10.0),
        min(1.0, sla_dice / 4.0),
        max(-1.0, min(1.0, sla_fix / 10.0)),
        min(1.0, reach / 6.0),
        min(1.0, rng_d / 8.0),
    ]


def _misc(unit: Optional[Unit]) -> List[float]:
    if unit is None:
        return [0.0] * N_MISC
    slancio_bid = max(0, unit.slancio - 1)  # 1 slancio riservato a movimento
    return [
        1.0 if _is_ranged_only(unit) else 0.0,
        min(1.0, _thrown_count(unit) / 3.0),
        1.0 if _has_backup(unit) else 0.0,
        min(1.0, _reload_status(unit) / 7.0),
        min(1.0, slancio_bid / 20.0),
    ]


def _position_relative(state: GameState, me: Optional[Unit], enemy: Optional[Unit]) -> List[float]:
    if me is None or enemy is None or not me.alive or not enemy.alive:
        return [0.0] * N_POSITION_REL
    dq = (enemy.position.q - me.position.q) / 24.0
    dr = (enemy.position.r - me.position.r) / 14.0
    dist = base_distance(me.position, enemy.position)
    vis = 0
    if compute_los is not None:
        try:
            los = compute_los(me, enemy, state.units)
            vis = los.visibility
        except Exception:
            vis = 0
    my_reach = _weapon_reach(me)
    my_ranged = _weapon_ranged_distance(me)
    return [
        max(-1.0, min(1.0, dq)),
        max(-1.0, min(1.0, dr)),
        min(1.0, dist / 20.0),
        min(1.0, vis / 7.0),
        1.0 if dist <= my_reach else 0.0,
        1.0 if (my_ranged > 0 and dist <= my_ranged) else 0.0,
    ]


def _engagement(state: GameState, me: Optional[Unit]) -> List[float]:
    if me is None or not me.alive:
        return [0.0] * N_ENGAGEMENT
    enemies = [u for u in state.units.values() if u.faction != me.faction and u.alive]
    allies = [u for u in state.units.values() if u.faction == me.faction and u.alive and u.id != me.id]
    my_reach = _weapon_reach(me)
    my_ranged = _weapon_ranged_distance(me)
    n_threats = sum(1 for e in enemies if base_distance(e.position, me.position) <= _weapon_reach(e))
    n_attackable = sum(1 for e in enemies if base_distance(e.position, me.position) <= max(my_reach, my_ranged))
    n_allies_close = sum(1 for a in allies if base_distance(a.position, me.position) <= 2)
    n_los = 0
    if compute_los is not None:
        for e in enemies:
            try:
                los = compute_los(me, e, state.units)
                if los.visibility > 0: n_los += 1
            except Exception:
                pass
    return [
        min(1.0, n_threats / 5.0),
        min(1.0, n_attackable / 5.0),
        min(1.0, n_allies_close / 5.0),
        min(1.0, n_los / 5.0),
    ]


def _enemy_secondary(state: GameState, me: Optional[Unit], main_enemy: Optional[Unit]) -> List[float]:
    if me is None or not me.alive:
        return [0.0] * N_ENEMY_SECONDARY
    enemies = [u for u in state.units.values() if u.faction != me.faction and u.alive]
    others = [e for e in enemies if main_enemy is None or e.id != main_enemy.id]
    if not others:
        return [0.0] * N_ENEMY_SECONDARY
    hps = [e.hp / max(1, e.hp_max) for e in others]
    dists = [base_distance(e.position, me.position) for e in others]
    avg_hp = sum(hps) / len(hps)
    hp_std = float(np.std(hps)) if len(hps) > 1 else 0.0
    return [
        min(hps),
        max(hps),
        min(1.0, hp_std),
        min(1.0, (sum(dists) / len(dists)) / 20.0),
        min(1.0, min(dists) / 20.0),
    ]


def _team_aggregate(state: GameState, faction: str) -> List[float]:
    units = [u for u in state.units.values() if u.faction == faction]
    alive = [u for u in units if u.alive]
    n = len(alive)
    if n == 0:
        return [0.0] * N_TEAM_AGGREGATE
    hp_sum = sum(u.hp for u in alive)
    hp_max_sum = sum(u.hp_max for u in alive) or 1
    avg_hp_pct = hp_sum / hp_max_sum
    atk_potentials = [_best_attack_outcome(u)[1] + _best_attack_outcome(u)[0] * 3.5 for u in alive]
    max_atk = max(atk_potentials) if atk_potentials else 0
    total_rd = sum(_armor_rd(u) for u in alive)
    max_reach = max((_weapon_reach(u) for u in alive), default=0)
    has_ranged = any(_weapon_ranged_distance(u) > 0 for u in alive)
    avg_slancio = sum(u.slancio for u in alive) / n
    return [
        min(1.0, n / 10.0),
        min(1.0, hp_sum / 200.0),
        avg_hp_pct,
        min(1.0, max_atk / 25.0),
        min(1.0, total_rd / 60.0),
        min(1.0, max_reach / 6.0),
        1.0 if has_ranged else 0.0,
        min(1.0, avg_slancio / 20.0),
    ]


def _nearest_ally(state: GameState, me: Optional[Unit]) -> List[float]:
    if me is None or not me.alive:
        return [0.0] * N_NEAREST_ALLY
    allies = [u for u in state.units.values() if u.faction == me.faction and u.alive and u.id != me.id]
    if not allies:
        return [0.0, 0.0, 0.0, 0.0, 0.0]
    nearest = min(allies, key=lambda a: base_distance(a.position, me.position))
    dist = base_distance(nearest.position, me.position)
    hp_pct = nearest.hp / max(1, nearest.hp_max)
    atk_dice, atk_fix = _best_attack_outcome(nearest)
    return [
        min(1.0, dist / 20.0),
        hp_pct,
        min(1.0, (atk_fix + atk_dice * 3.5) / 25.0),
        1.0 if _weapon_ranged_distance(nearest) > 0 else 0.0,
        1.0,  # is_alive (per coerenza con padding zero quando no ally)
    ]


def _combat_context(state: GameState, me: Optional[Unit]) -> List[float]:
    """Info su pending attack action (se in fase declaring/awaiting-defense)."""
    pending = getattr(state, 'pending_action', None)
    if pending is None or me is None:
        return [0.0] * N_COMBAT_CONTEXT
    attacker = state.units.get(getattr(pending, 'attacker_id', ''))
    defender = state.units.get(getattr(pending, 'target_id', ''))
    if attacker is None or defender is None:
        return [0.0] * N_COMBAT_CONTEXT
    dist = base_distance(attacker.position, defender.position)
    is_ranged = getattr(pending, 'is_ranged', False)
    atk_dice = getattr(pending, 'attacker_dice_chosen', 0) or 0
    i_am_attacker = 1.0 if attacker.id == me.id else 0.0
    return [
        1.0,
        min(1.0, dist / 20.0),
        1.0 if is_ranged else 0.0,
        min(1.0, atk_dice / 3.0),
        i_am_attacker,
    ]


def _skirmish_meta(state: GameState, me: Optional[Unit]) -> List[float]:
    if me is None:
        return [0.0] * N_SKIRMISH_META
    units_self = [u for u in state.units.values() if u.faction == me.faction]
    units_opp = [u for u in state.units.values() if u.faction != me.faction]
    ts_self = len(units_self)
    ts_opp = len(units_opp)
    is_skirmish = 1.0 if (ts_self > 1 or ts_opp > 1) else 0.0
    round_num = getattr(state, 'round', 1)
    advantage = (ts_self - ts_opp)
    return [
        is_skirmish,
        min(1.0, ts_self / 10.0),
        min(1.0, ts_opp / 10.0),
        min(1.0, round_num / 12.0),
        max(-1.0, min(1.0, advantage / 5.0)),
    ]


# ─────────────────────────────────────────────────────────────────────────
# Main entrypoint
# ─────────────────────────────────────────────────────────────────────────

def build_obs_v4(
    state: GameState,
    agent_faction: str,
    agent_unit_id: str,
    agent_enemy_id: Optional[str] = None,
) -> np.ndarray:
    """Costruisce vettore obs V4 (114 features) per l'unit attiva."""
    me = state.units.get(agent_unit_id)
    enemy = state.units.get(agent_enemy_id) if agent_enemy_id else None
    opp_faction = "B" if agent_faction == "A" else "A"

    out: List[float] = []
    # G1 self_dynamic
    out.extend(_self_dynamic(me))
    # G2 self combat
    out.extend(_combat_derived(me))
    # G3 self misc
    out.extend(_misc(me))
    # G4 enemy_main dynamic
    out.extend(_self_dynamic(enemy))
    # G5 enemy_main combat
    out.extend(_combat_derived(enemy))
    # G6 enemy_main misc
    out.extend(_misc(enemy))
    # G7 position rel
    out.extend(_position_relative(state, me, enemy))
    # G8 engagement
    out.extend(_engagement(state, me))
    # G9 enemy roster secondary
    out.extend(_enemy_secondary(state, me, enemy))
    # G10 team self agg
    out.extend(_team_aggregate(state, agent_faction))
    # G11 team opp agg
    out.extend(_team_aggregate(state, opp_faction))
    # G12 nearest ally
    out.extend(_nearest_ally(state, me))
    # G13 phase
    out.extend(_phase_meta(state, agent_faction, False))
    # G14 bid context
    out.extend(_bid_context(state, agent_faction))
    # G15 combat context
    out.extend(_combat_context(state, me))
    # G16 skirmish meta
    out.extend(_skirmish_meta(state, me))

    if len(out) != N_FEATURES_TOTAL_V4:
        raise RuntimeError(
            f"obs_v4 length mismatch: got {len(out)} expected {N_FEATURES_TOTAL_V4}"
        )
    return np.asarray(out, dtype=np.float32)


__all__ = ["build_obs_v4", "N_FEATURES_TOTAL_V4"]
