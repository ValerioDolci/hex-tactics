/**
 * Student MLP Skirmish 1v1 — modello specializzato per duelli 1v1.
 *
 * Sprint 3 follow-up (2026-05-15 sera): trained MAPPO + warm start dal Stage 3
 * (skirmish multi-purpose). Specializzato in 1-2v2, batte Hard Full storico
 * (197K params) con solo 17K params.
 *
 * Performance vs Hard Full in 1v1: ~88-93% WR (Hard fa solo 6-7%).
 * Performance: 98% in 1v1, 94% in 2v2, 86% in 3v3, ma 42% in 4v4 (overfitted 1v1).
 * Per skirmish 4v4 usa il modello "skirmish" standard.
 *
 * Riferimento: Sprint 3 Phase 3.D (Stage 4)
 */

import { GameState } from '@core/state';
import { Unit, UnitId } from '@entities/Unit';
import { GameEvent } from '@core/events';
import { buildObsV3, N_FEATURES_TOTAL_V3 } from '@ai/obsFeaturesV3';
import { legalMoves } from '@ai/legalMoves';
import { pickTargetForAction } from '@ai/basicAi';
import {
  studentMlpSkirmish1v1Forward,
  STUDENT_SKIRMISH_1V1_INPUT_DIM,
  STUDENT_SKIRMISH_1V1_OUTPUT_DIM,
} from '@ai/studentMlpWeightsSkirmish1v1';
import { getWeapon } from '@data/weapons';

const MAX_ACTIONS = STUDENT_SKIRMISH_1V1_OUTPUT_DIM;

export function aiDecideStudentMlpSkirmish1v1(
  state: GameState,
  unitId: UnitId,
  opts: { deterministic?: boolean } = {},
): GameEvent {
  const unit: Unit | undefined = state.units[unitId];
  if (!unit) return { type: 'END_TURN' };

  const moves = legalMoves(state, unitId);
  if (moves.length === 0) return { type: 'END_TURN' };

  const enemy = pickTargetForAction(state, unit, { positionOverride: unit.positionAtTurnStart });
  if (!enemy) return moves[0];

  const obs = buildObsV3(state, {
    agentFaction: unit.faction,
    agentUnitId: unitId,
    agentEnemyId: enemy.id,
  });
  if (obs.length !== N_FEATURES_TOTAL_V3) {
    console.warn(`[studentMlpAiSkirmish1v1] obs V3 length mismatch, fallback`);
    return moves[0];
  }
  if (STUDENT_SKIRMISH_1V1_INPUT_DIM !== N_FEATURES_TOTAL_V3) {
    console.warn(`[studentMlpAiSkirmish1v1] input_dim mismatch, fallback`);
    return moves[0];
  }

  let logits: Float32Array;
  try {
    logits = studentMlpSkirmish1v1Forward(obs);
  } catch (e) {
    console.warn('[studentMlpAiSkirmish1v1] inferenza fallita, fallback heuristic', e);
    const attack = moves.find((m) => m.type === 'DECLARE_ATTACK');
    if (attack) return attack;
    return moves[0];
  }

  const masked = new Float32Array(MAX_ACTIONS);
  for (let i = 0; i < MAX_ACTIONS; i++) masked[i] = i < moves.length ? logits[i] : -Infinity;

  let actionId: number;
  const deterministic = opts.deterministic ?? true;
  if (deterministic) {
    let best = 0, bestVal = -Infinity;
    for (let i = 0; i < masked.length; i++) {
      if (masked[i] > bestVal) { bestVal = masked[i]; best = i; }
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
    let cum = 0; actionId = 0;
    for (let i = 0; i < MAX_ACTIONS; i++) {
      cum += probs[i];
      if (r <= cum) { actionId = i; break; }
    }
  }

  if (actionId < 0 || actionId >= moves.length) {
    const attack = moves.find((m) => m.type === 'DECLARE_ATTACK');
    if (attack) return attack;
    return moves[moves.length - 1];
  }

  const chosen = moves[actionId];
  if (chosen.type === 'MOVE' && unit.weapon) {
    const w = getWeapon(unit.weapon);
    const isRangedOnly = !!(w && w.range && w.range.distance != null && w.range.reach == null);
    if (isRangedOnly) {
      const rangedAttack = moves.find((m) => m.type === 'DECLARE_ATTACK' && m.isRanged === true);
      if (rangedAttack) return rangedAttack;
      const reload = moves.find((m) => m.type === 'RELOAD');
      if (reload) return reload;
      const end = moves.find((m) => m.type === 'END_TURN');
      if (end) return end;
    }
  }
  return chosen;
}
