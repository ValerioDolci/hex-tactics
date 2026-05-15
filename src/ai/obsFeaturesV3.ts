/**
 * Observation v3 — team-aware (Sprint 3 Phase 3.1).
 *
 * Estende V2 (153 features, 1v1-only) con:
 *   - **Rimosse**: G8 history (60 features zero-padded mai usate)
 *   - **Aggiunte**: G11 team_self (8) + G12 team_opp (8) + G13 pos_in_team (6) + G14 skirmish_meta (3)
 *
 * Layout V3 (118 obs features):
 *   G1-G7  riusati invariati da V2 (77 feat)
 *   G9-G10 invariati da V2 (16 feat) — G8 history skippata
 *   G11    team_self      (8)   NEW
 *   G12    team_opp       (8)   NEW
 *   G13    pos_in_team    (6)   NEW
 *   G14    skirmish_meta  (3)   NEW
 *
 * Totale: 5+5+21+21+7+4+14+12+4 + 8+8+6+3 = 118
 *
 * Decisioni di design (vedi OBS_V3_DESIGN.md, Valerio 2026-05-15):
 *   D1: am_anchor_tank = equip-based (armor=pesante OR offhand=scudo_pesante)
 *   D2: am_main_dps = hardcoded list (mazza, ascia_2h, balestra)
 *   D3: team aggregates includono unit a slancio 0
 *
 * Porting parità con `python/hex_tactics/ai/obs_features_v3.py`.
 */

import { GameState } from '@core/state';
import { Unit, FactionId } from '@entities/Unit';
import { baseDistance } from '@core/hex/base';

// Riusa l'obs V2 per i 93 features comuni (skip history)
import {
  buildObsV2,
  N_FEATURES_TOTAL_V2,
} from '@ai/obsFeaturesV2';

// ─────────────────────────────────────────────────────────────────────────
// Layout V3
// ─────────────────────────────────────────────────────────────────────────

export const N_TEAM_SELF = 8;
export const N_TEAM_OPP = 8;
export const N_POS_IN_TEAM = 6;
export const N_SKIRMISH_META = 3;

// Indici in V2: G8 history = [77, 137). Mantieni V2 senza history = 153 - 60 = 93.
const V2_HISTORY_START = 77;
const V2_HISTORY_END = 137;
export const N_FEATURES_V2_KEPT = N_FEATURES_TOTAL_V2 - (V2_HISTORY_END - V2_HISTORY_START);
// = 153 - 60 = 93

export const N_FEATURES_TOTAL_V3 =
  N_FEATURES_V2_KEPT +
  N_TEAM_SELF + N_TEAM_OPP + N_POS_IN_TEAM + N_SKIRMISH_META;
// = 93 + 25 = 118

// ─────────────────────────────────────────────────────────────────────────
// Constants per pos_in_team flags (D1 + D2 hardcoded, allineato Python)
// ─────────────────────────────────────────────────────────────────────────

const ANCHOR_ARMOR_IDS = new Set(['armatura_pesante']);
const ANCHOR_SHIELD_IDS = new Set(['scudo_pesante']);
const MAIN_DPS_WEAPON_IDS = new Set(['mazza', 'ascia_2h', 'balestra']);

// Normalizzazioni
const MAX_TEAM_SIZE = 10;
const MAX_HP_PER_UNIT = 20;
const MAX_SLANCIO = 30;
const MAX_IMPETO = 30;
const MAP_MAX_DIST = 20;
const MELEE_REACH = 1;

// ─────────────────────────────────────────────────────────────────────────
// G11/G12 team aggregates
// ─────────────────────────────────────────────────────────────────────────

function aliveUnitsByFaction(state: GameState, faction: FactionId): Unit[] {
  const units = Object.values(state.units).filter((u) => u.faction === faction && u.alive);
  // Sort deterministico per id (parità Python)
  units.sort((a, b) => a.id.localeCompare(b.id));
  return units;
}

function minDistToTeam(unit: Unit, oppTeam: Unit[]): number {
  if (oppTeam.length === 0) return MAP_MAX_DIST;
  let m = Infinity;
  for (const o of oppTeam) {
    const d = baseDistance(unit.position, o.position);
    if (d < m) m = d;
  }
  return m;
}

function teamAggregates(state: GameState, faction: FactionId, oppFaction: FactionId): number[] {
  const team = aliveUnitsByFaction(state, faction);
  const oppTeam = aliveUnitsByFaction(state, oppFaction);

  if (team.length === 0) return new Array(N_TEAM_SELF).fill(0);

  const n = team.length;
  let hpTotal = 0, hpMaxTotal = 0, slancioTotal = 0, impetoTotal = 0;
  let distSum = 0;
  let nInMeleeThreat = 0;
  let nLoaded = 0;

  for (const u of team) {
    hpTotal += u.hp;
    hpMaxTotal += u.hpMax;
    slancioTotal += u.slancio;
    impetoTotal += u.impeto;
    if (oppTeam.length > 0) distSum += minDistToTeam(u, oppTeam);
    else distSum += MAP_MAX_DIST;
    // n_in_melee_threat: 1 se almeno un opp adiacente
    for (const o of oppTeam) {
      if (baseDistance(u.position, o.position) <= MELEE_REACH) {
        nInMeleeThreat++;
        break;
      }
    }
    if (u.weaponLoaded) nLoaded++;
  }

  const distAvg = distSum / n;

  return [
    n / MAX_TEAM_SIZE,
    (hpTotal / n) / MAX_HP_PER_UNIT,
    hpMaxTotal > 0 ? hpTotal / hpMaxTotal : 0,
    (slancioTotal / n) / MAX_SLANCIO,
    (impetoTotal / n) / MAX_IMPETO,
    distAvg / MAP_MAX_DIST,
    nInMeleeThreat / MAX_TEAM_SIZE,
    nLoaded / MAX_TEAM_SIZE,
  ];
}

// ─────────────────────────────────────────────────────────────────────────
// G13 pos_in_team
// ─────────────────────────────────────────────────────────────────────────

function isAnchorTank(unit: Unit): boolean {
  if (unit.armor && ANCHOR_ARMOR_IDS.has(unit.armor)) return true;
  if (unit.offhand && ANCHOR_SHIELD_IDS.has(unit.offhand)) return true;
  return false;
}

function isMainDps(unit: Unit): boolean {
  return !!(unit.weapon && MAIN_DPS_WEAPON_IDS.has(unit.weapon));
}

function posInTeam(state: GameState, me: Unit | undefined, oppTeam: Unit[]): number[] {
  if (!me || !me.alive) return new Array(N_POS_IN_TEAM).fill(0);

  let team = aliveUnitsByFaction(state, me.faction);
  if (!team.find((u) => u.id === me.id)) team = [me];

  if (team.length === 1) {
    const amAnchor = isAnchorTank(me) ? 1 : 0;
    const amDps = isMainDps(me) ? 1 : 0;
    return [1, 1, 1, amAnchor, amDps, 0.5];
  }

  let hpMin = Infinity, hpMax = -Infinity;
  for (const u of team) {
    if (u.hp < hpMin) hpMin = u.hp;
    if (u.hp > hpMax) hpMax = u.hp;
  }

  const amMostInjured = me.hp === hpMin ? 1 : 0;
  const amMostFresh = me.hp === hpMax ? 1 : 0;

  let amClosest = 0;
  if (oppTeam.length > 0) {
    const myDist = minDistToTeam(me, oppTeam);
    let teamMinDist = Infinity;
    for (const u of team) {
      const d = minDistToTeam(u, oppTeam);
      if (d < teamMinDist) teamMinDist = d;
    }
    if (myDist === teamMinDist) amClosest = 1;
  }

  const amAnchor = isAnchorTank(me) ? 1 : 0;
  const amDps = isMainDps(me) ? 1 : 0;

  // rank_hp_norm: posizione asc nei HP del team
  const sortedHp = team.map((u) => u.hp).sort((a, b) => a - b);
  const rank = sortedHp.indexOf(me.hp);
  const rankNorm = team.length > 1 ? rank / (team.length - 1) : 0.5;

  return [amMostInjured, amMostFresh, amClosest, amAnchor, amDps, rankNorm];
}

// ─────────────────────────────────────────────────────────────────────────
// G14 skirmish meta
// ─────────────────────────────────────────────────────────────────────────

function skirmishMeta(state: GameState, agentFaction: FactionId): number[] {
  const oppFaction: FactionId = agentFaction === 'A' ? 'B' : 'A';
  let nSelf = 0, nOpp = 0;
  for (const u of Object.values(state.units)) {
    if (!u.alive) continue;
    if (u.faction === agentFaction) nSelf++;
    else if (u.faction === oppFaction) nOpp++;
  }
  const isSkirmish = (nSelf + nOpp) > 2 ? 1 : 0;
  return [
    isSkirmish,
    nSelf / MAX_TEAM_SIZE,
    nOpp / MAX_TEAM_SIZE,
  ];
}

// ─────────────────────────────────────────────────────────────────────────
// Main entry point
// ─────────────────────────────────────────────────────────────────────────

export interface BuildObsV3Options {
  agentFaction: FactionId;
  agentUnitId?: string;
  agentEnemyId?: string;
  enforceSimultaneousPrivacy?: boolean;
}

export function buildObsV3(state: GameState, opts: BuildObsV3Options): Float32Array {
  const obsV2 = buildObsV2(state, {
    agentFaction: opts.agentFaction,
    agentUnitId: opts.agentUnitId,
    agentEnemyId: opts.agentEnemyId,
    enforceSimultaneousPrivacy: opts.enforceSimultaneousPrivacy,
  });

  // Filtra V2: rimuovi gli indici di history (77..137 esclusi)
  const v2Kept = new Float32Array(N_FEATURES_V2_KEPT);
  let dst = 0;
  for (let i = 0; i < V2_HISTORY_START; i++) v2Kept[dst++] = obsV2[i];
  for (let i = V2_HISTORY_END; i < N_FEATURES_TOTAL_V2; i++) v2Kept[dst++] = obsV2[i];

  // Find me (per pos_in_team)
  let me: Unit | undefined;
  if (opts.agentUnitId) me = state.units[opts.agentUnitId];
  if (!me) {
    for (const u of Object.values(state.units)) {
      if (u.faction === opts.agentFaction) { me = u; break; }
    }
  }
  const oppFaction: FactionId = opts.agentFaction === 'A' ? 'B' : 'A';
  const oppTeam = aliveUnitsByFaction(state, oppFaction);

  // Compose V3
  const out = new Float32Array(N_FEATURES_TOTAL_V3);
  let off = 0;
  for (let i = 0; i < N_FEATURES_V2_KEPT; i++) out[off++] = v2Kept[i];

  const tSelf = teamAggregates(state, opts.agentFaction, oppFaction);
  for (let i = 0; i < N_TEAM_SELF; i++) out[off++] = tSelf[i];

  const tOpp = teamAggregates(state, oppFaction, opts.agentFaction);
  for (let i = 0; i < N_TEAM_OPP; i++) out[off++] = tOpp[i];

  const pos = posInTeam(state, me, oppTeam);
  for (let i = 0; i < N_POS_IN_TEAM; i++) out[off++] = pos[i];

  const meta = skirmishMeta(state, opts.agentFaction);
  for (let i = 0; i < N_SKIRMISH_META; i++) out[off++] = meta[i];

  if (off !== N_FEATURES_TOTAL_V3) {
    throw new Error(`obs_v3 feature count mismatch: got ${off}, expected ${N_FEATURES_TOTAL_V3}`);
  }
  return out;
}
