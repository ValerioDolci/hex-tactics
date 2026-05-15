/**
 * Student MLP Skirmish AI — modello specializzato per skirmish NvN.
 *
 * Sprint 3: addestrato via MAPPO + warm-start curriculum (2v2 → 4v4).
 *
 * Differenze vs `studentMlpAi.ts` (Hard Full 1v1) e `studentMlpAiLite.ts` (B variant):
 *  - **Obs V3 team-aware** (118 features) invece di V2 (153, 1v1 only)
 *  - **Distillato da MAPPO** (CTDE), non da Deep CFR — coordinamento team emerge
 *  - **Performance**: WR 82-90% vs basic_ai in skirmish 2v2/3v3/4v4
 *    (vs Hard-lite che era 7-13% in skirmish — +12...+30x miglioramento)
 *  - **Ridotto**: ~30K params, ~120KB inline base64
 *
 * NB: usa Obs V3, NON filtra features (input_dim=118 = 40 obs V3 + 78 build).
 * Vedi `obsFeaturesV3.ts` per layout features.
 *
 * Riferimento: SPRINT3_PLAN_V2.md, python/cfr/skirmish_mappo.py + distill_skirmish_to_mlp.py
 */

import { GameState } from '@core/state';
import { Unit, UnitId } from '@entities/Unit';
import { GameEvent } from '@core/events';
import { buildObsV3, N_FEATURES_TOTAL_V3 } from '@ai/obsFeaturesV3';
import { legalMoves } from '@ai/legalMoves';
import { pickTargetForAction } from '@ai/basicAi';
import {
  studentMlpSkirmishForward,
  STUDENT_SKIRMISH_INPUT_DIM,
  STUDENT_SKIRMISH_OUTPUT_DIM,
} from '@ai/studentMlpWeightsSkirmish';
import { getWeapon } from '@data/weapons';

const MAX_ACTIONS = STUDENT_SKIRMISH_OUTPUT_DIM;

/**
 * Decisione AI con MLP skirmish (distillato da MAPPO).
 */
export function aiDecideStudentMlpSkirmish(
  state: GameState,
  unitId: UnitId,
  opts: { deterministic?: boolean } = {},
): GameEvent {
  const unit: Unit | undefined = state.units[unitId];
  if (!unit) return { type: 'END_TURN' };

  const moves = legalMoves(state, unitId);
  if (moves.length === 0) return { type: 'END_TURN' };

  // Main threat per obs V3 (G2 enemy_stats + G4 equip_enemy + G6 position vs main threat).
  // In V3 il modello vede ANCHE team aggregates (G11/G12) → coordinamento team emerge.
  const enemy = pickTargetForAction(state, unit, { positionOverride: unit.positionAtTurnStart });
  if (!enemy) return moves[0];

  const obs = buildObsV3(state, {
    agentFaction: unit.faction,
    agentUnitId: unitId,
    agentEnemyId: enemy.id,
  });
  if (obs.length !== N_FEATURES_TOTAL_V3) {
    console.warn(`[studentMlpAiSkirmish] obs V3 length mismatch: got ${obs.length} expected ${N_FEATURES_TOTAL_V3}, fallback`);
    return moves[0];
  }
  // Note: il distillato MAPPO usa SOLO obs V3 (no build features). Quindi input_dim = N_FEATURES_TOTAL_V3.
  if (STUDENT_SKIRMISH_INPUT_DIM !== N_FEATURES_TOTAL_V3) {
    console.warn(`[studentMlpAiSkirmish] input_dim mismatch (model=${STUDENT_SKIRMISH_INPUT_DIM}, V3=${N_FEATURES_TOTAL_V3}), fallback`);
    return moves[0];
  }

  let logits: Float32Array;
  try {
    logits = studentMlpSkirmishForward(obs);
  } catch (e) {
    console.warn('[studentMlpAiSkirmish] inferenza fallita, fallback heuristic', e);
    const attack = moves.find((m) => m.type === 'DECLARE_ATTACK');
    if (attack) return attack;
    return moves[0];
  }

  // Mask invalid actions
  const masked = new Float32Array(MAX_ACTIONS);
  for (let i = 0; i < MAX_ACTIONS; i++) masked[i] = i < moves.length ? logits[i] : -Infinity;

  let actionId: number;
  const deterministic = opts.deterministic ?? true;
  if (deterministic) {
    let best = 0;
    let bestVal = -Infinity;
    for (let i = 0; i < masked.length; i++) {
      if (masked[i] > bestVal) {
        bestVal = masked[i];
        best = i;
      }
    }
    actionId = best;
  } else {
    let mx = -Infinity;
    for (let i = 0; i < MAX_ACTIONS; i++) if (masked[i] > mx) mx = masked[i];
    const probs = new Float32Array(MAX_ACTIONS);
    let sum = 0;
    for (let i = 0; i < MAX_ACTIONS; i++) {
      probs[i] = isFinite(masked[i]) ? Math.exp(masked[i] - mx) : 0;
      sum += probs[i];
    }
    for (let i = 0; i < MAX_ACTIONS; i++) probs[i] /= sum;
    const r = Math.random();
    let cum = 0;
    actionId = 0;
    for (let i = 0; i < MAX_ACTIONS; i++) {
      cum += probs[i];
      if (r <= cum) {
        actionId = i;
        break;
      }
    }
  }

  if (actionId < 0 || actionId >= moves.length) {
    const attack = moves.find((m) => m.type === 'DECLARE_ATTACK');
    if (attack) return attack;
    const move = moves.find((m) => m.type === 'MOVE');
    if (move) return move;
    return moves[moves.length - 1];
  }

  // Safety net per ranged-only (stesso pattern degli altri MLP)
  const chosen = moves[actionId];
  if (chosen.type === 'MOVE' && unit.weapon) {
    const w = getWeapon(unit.weapon);
    const isRangedOnly = !!(w && w.range && w.range.distance != null && w.range.reach == null);
    if (isRangedOnly) {
      const rangedAttack = moves.find(
        (m) => m.type === 'DECLARE_ATTACK' && m.isRanged === true,
      );
      if (rangedAttack) return rangedAttack;
      const reload = moves.find((m) => m.type === 'RELOAD');
      if (reload) return reload;
      const end = moves.find((m) => m.type === 'END_TURN');
      if (end) return end;
    }
  }

  return chosen;
}
