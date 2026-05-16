/**
 * Student MLP Skirmish MASTER EXT — generalist esteso fino a 5v5 + asimmetrici.
 *
 * Sprint 3 Stage 5c (2026-05-16): fine-tuning di Stage 5b con curriculum esteso
 * team_size_pool=[1,2,3,4,5] + allow_asymmetric=True (es. 1v4, 2v5).
 *
 * Performance vs basic_ai (eval 30 ep/cell):
 *   1v1: 97%  | 2v2: 87%  | 3v3: 83%  | 4v4: 80%  | 5v5: 53%
 *
 * Confronto con 5b ("Maestro Generalista" standard):
 *   • 1v1: +5pt (97 vs 92)  ← migliora il duello
 *   • 2v2: -5pt | 3v3: -7pt | 4v4: -4pt  ← trade-off generalizzazione
 *   • 5v5: nuovo (5b era 3% fuori dominio)
 *
 * Quando usarlo:
 *  - Vuoi un avversario esperto in DUELLI (1v1)
 *  - Vuoi giocare formati grandi 5v5 (non supportati da 5b)
 *  - Per skirmish standard 2v2-4v4: meglio Stage 5b
 *
 * Architettura: 32K params, 170KB inline base64 (hidden 96 × 3 layers).
 *
 * Riferimento: Sprint 3 Stage 5c, python/cfr/skirmish_mappo.py + balance test 2026-05-16
 */

import { GameState } from '@core/state';
import { Unit, UnitId } from '@entities/Unit';
import { GameEvent } from '@core/events';
import { buildObsV3, N_FEATURES_TOTAL_V3 } from '@ai/obsFeaturesV3';
import { legalMoves } from '@ai/legalMoves';
import { pickTargetForAction } from '@ai/basicAi';
import {
  studentMlpSkirmishMasterExtForward,
  STUDENT_SKIRMISH_MASTER_EXT_INPUT_DIM,
  STUDENT_SKIRMISH_MASTER_EXT_OUTPUT_DIM,
} from '@ai/studentMlpWeightsSkirmishMasterExt';
import { getWeapon } from '@data/weapons';

const MAX_ACTIONS = STUDENT_SKIRMISH_MASTER_EXT_OUTPUT_DIM;

/**
 * Decisione AI con MLP skirmish (distillato da MAPPO).
 */
export function aiDecideStudentMlpSkirmishMasterExt(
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
  if (STUDENT_SKIRMISH_MASTER_EXT_INPUT_DIM !== N_FEATURES_TOTAL_V3) {
    console.warn(`[studentMlpAiSkirmish] input_dim mismatch (model=${STUDENT_SKIRMISH_MASTER_EXT_INPUT_DIM}, V3=${N_FEATURES_TOTAL_V3}), fallback`);
    return moves[0];
  }

  let logits: Float32Array;
  try {
    logits = studentMlpSkirmishMasterExtForward(obs);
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
