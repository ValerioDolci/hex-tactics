/**
 * Student MLP Lite AI — variante leggera del studentMlpAi (B variant).
 *
 * Differenze vs `studentMlpAi.ts`:
 *  - **Pesi più piccoli**: 52K params (vs 197K = -74%)
 *  - **Bundle JS**: ~270KB inline (vs ~770KB = -65%)
 *  - **Inference ~2-4× più rapida** (per skirmish 10v10 = -75% lag su turn AI)
 *  - **Performance**: avg|Δ| vs teacher = 0.092 (vs FULL 0.081). Perdita ~14%.
 *
 * Filtering features:
 *  L'MLP Lite usa SOLO 45 obs feature su 153 (le top per importance dal pruning
 *  analysis 2026-05-15). Le obs vengono filtrate via `STUDENT_LITE_OBS_KEEP_IDX`
 *  prima dell'inferenza. Build features (78) restano intatte (importanti per
 *  multi-matchup transfer).
 *
 * Riferimento: /tmp/export_variant_jsweights.py + sessione 2026-05-15 sera
 */

import { GameState } from '@core/state';
import { Unit, UnitId } from '@entities/Unit';
import { GameEvent } from '@core/events';
import { buildObsV2, N_FEATURES_TOTAL_V2 } from '@ai/obsFeaturesV2';
import { buildToFeatures, BUILD_FEATURES_DIM } from '@ai/buildFeatures';
import { legalMoves } from '@ai/legalMoves';
import { pickTargetForAction } from '@ai/basicAi';
import {
  studentMlpLiteForward,
  STUDENT_LITE_INPUT_DIM,
  STUDENT_LITE_OUTPUT_DIM,
  STUDENT_LITE_OBS_KEEP_IDX,
  STUDENT_LITE_OBS_KEPT,
  STUDENT_LITE_BUILD_DIM,
} from '@ai/studentMlpWeightsLite';
import { getWeapon } from '@data/weapons';

const MAX_ACTIONS = STUDENT_LITE_OUTPUT_DIM;

/**
 * Decisione AI con MLP distillato Lite (variant B).
 *
 * @param state - GameState
 * @param unitId - unità che agisce
 * @param opts.deterministic - true (argmax, default) o false (sample dalla policy)
 */
export function aiDecideStudentMlpLite(
  state: GameState,
  unitId: UnitId,
  opts: { deterministic?: boolean } = {},
): GameEvent {
  const unit: Unit | undefined = state.units[unitId];
  if (!unit) return { type: 'END_TURN' };

  const moves = legalMoves(state, unitId);
  if (moves.length === 0) return { type: 'END_TURN' };

  // In NvN, scegli il "main threat" via euristica (stesso pattern di studentMlpAi)
  const enemy = pickTargetForAction(state, unit, { positionOverride: unit.positionAtTurnStart });
  if (!enemy) return moves[0];

  // Build obs vector (153) — verrà filtrato a OBS_KEPT (45) dopo
  const obsFull = buildObsV2(state, {
    agentFaction: unit.faction,
    agentUnitId: unitId,
    agentEnemyId: enemy.id,
  });
  if (obsFull.length !== N_FEATURES_TOTAL_V2) {
    console.warn(`[studentMlpAiLite] obs length mismatch: got ${obsFull.length} expected ${N_FEATURES_TOTAL_V2}, fallback`);
    return moves[0];
  }
  const buildSelf = buildToFeatures(unit);
  const buildOpp = buildToFeatures(enemy);
  if (buildSelf.length !== BUILD_FEATURES_DIM || buildOpp.length !== BUILD_FEATURES_DIM) {
    console.warn(`[studentMlpAiLite] build features mismatch, fallback`);
    return moves[0];
  }
  if (BUILD_FEATURES_DIM !== STUDENT_LITE_BUILD_DIM) {
    console.warn(`[studentMlpAiLite] BUILD_FEATURES_DIM mismatch (TS=${BUILD_FEATURES_DIM}, model=${STUDENT_LITE_BUILD_DIM}), fallback`);
    return moves[0];
  }

  // Costruisci input filtrato: [obs_kept(45), build_self(39), build_opp(39)] = 123
  const input = new Float32Array(STUDENT_LITE_INPUT_DIM);
  for (let i = 0; i < STUDENT_LITE_OBS_KEPT; i++) {
    input[i] = obsFull[STUDENT_LITE_OBS_KEEP_IDX[i]];
  }
  for (let i = 0; i < BUILD_FEATURES_DIM; i++) {
    input[STUDENT_LITE_OBS_KEPT + i] = buildSelf[i];
  }
  for (let i = 0; i < BUILD_FEATURES_DIM; i++) {
    input[STUDENT_LITE_OBS_KEPT + BUILD_FEATURES_DIM + i] = buildOpp[i];
  }

  let logits: Float32Array;
  try {
    logits = studentMlpLiteForward(input);
  } catch (e) {
    console.warn('[studentMlpAiLite] inferenza fallita, fallback heuristic', e);
    const attack = moves.find((m) => m.type === 'DECLARE_ATTACK');
    if (attack) return attack;
    return moves[0];
  }

  // Mask invalid actions (solo i primi `moves.length` indici sono legali)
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

  // Safety net per ranged-only (stesso pattern di studentMlpAi)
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
