/**
 * Sprint 3 Phase 3.0 — Baseline skirmish: misura WR delle AI esistenti
 * (Heuristic, Hard-lite, Hard Full) in skirmish 2v2/3v3/4v4.
 *
 * Output: tabella numerica baseline per misurare i progressi Sprint 3.
 *
 * Run: RUN_BENCH=1 npx vitest run tests/sim/skirmish_baseline.test.ts
 */
import { describe, it, expect } from 'vitest';
import { createInitialState, GameState } from '@core/state';
import { reduce } from '@core/reducer';
import { unitFromPreset, getPreset } from '@data/presets';
import { aiDecideAction, aiDecideTurnStart, aiDecideAttackerDice, aiDecideDefense, aiDecideCarica, aiDecideBidMovement } from '@ai/basicAi';
import { aiDecideStudentMlp } from '@ai/studentMlpAi';
import { aiDecideStudentMlpLite } from '@ai/studentMlpAiLite';
import { offsetToAxial } from '@core/hex/coords';
import { Unit, FactionId } from '@entities/Unit';
import { GameEvent } from '@core/events';

type AiKind = 'heuristic' | 'hard-lite' | 'hard';

const PRESETS = ['arciere', 'spadaccino', 'tank'];

function buildSkirmishUnits(n: number, presetSeed: number): Unit[] {
  const units: Unit[] = [];
  const spacing = Math.max(2, Math.floor(16 / Math.max(1, n)));
  const midRow = 9;
  const startRow = Math.max(2, midRow - Math.floor(((n - 1) * spacing) / 2));
  // Mix di preset deterministico per varietà (non mirror, non spam mono-preset)
  for (let i = 0; i < n; i++) {
    const presetId = PRESETS[(presetSeed + i) % PRESETS.length];
    const preset = getPreset(presetId)!;
    const r = Math.min(16, startRow + i * spacing);
    units.push(Object.assign(unitFromPreset(preset, 'A' as FactionId, offsetToAxial({ col: 2, row: r })), { id: `A${i + 1}`, name: `A${i + 1}` }));
    units.push(Object.assign(unitFromPreset(preset, 'B' as FactionId, offsetToAxial({ col: 21, row: r })), { id: `B${i + 1}`, name: `B${i + 1}` }));
  }
  return units;
}

function aiDispatch(kind: AiKind, state: GameState, unitId: string, phase: GameState['phase']): GameEvent {
  // Per phase principali (turn-start + choosing-action) usa AI scelto.
  // Per sub-fasi (sempre) → AI heuristic come fallback (Hard non sempre genera l'event richiesto).
  if (phase === 'turn-start') {
    if (kind === 'hard-lite' || kind === 'hard') {
      const fn = kind === 'hard' ? aiDecideStudentMlp : aiDecideStudentMlpLite;
      const e = fn(state, unitId);
      if (e.type === 'START_TURN') return e;
      // fallback heuristic
      const dec = aiDecideTurnStart(state, unitId);
      return { type: 'START_TURN', slancioDice: dec.slancioDice, impetoToSlancio: dec.impetoToSlancio };
    }
    const dec = aiDecideTurnStart(state, unitId);
    return { type: 'START_TURN', slancioDice: dec.slancioDice, impetoToSlancio: dec.impetoToSlancio };
  }
  if (phase === 'choosing-action') {
    if (kind === 'hard-lite') return aiDecideStudentMlpLite(state, unitId);
    if (kind === 'hard') return aiDecideStudentMlp(state, unitId);
    return aiDecideAction(state, unitId);
  }
  if (phase === 'declaring-attack') {
    if (kind === 'hard-lite' || kind === 'hard') {
      const fn = kind === 'hard' ? aiDecideStudentMlp : aiDecideStudentMlpLite;
      const e = fn(state, unitId);
      if (e.type === 'CHOOSE_ATTACKER_DICE') return e;
    }
    return { type: 'CHOOSE_ATTACKER_DICE', diceN: aiDecideAttackerDice(state, unitId) };
  }
  if (phase === 'awaiting-defense') {
    const pa = state.pendingAction;
    if (!pa) return { type: 'CHOOSE_DEFENSE', defenseType: 'none', diceN: 0 };
    const defId = pa.targetId;
    if (kind === 'hard-lite' || kind === 'hard') {
      const fn = kind === 'hard' ? aiDecideStudentMlp : aiDecideStudentMlpLite;
      const e = fn(state, defId);
      if (e.type === 'CHOOSE_DEFENSE') return e;
    }
    const def = aiDecideDefense(state, defId);
    return { type: 'CHOOSE_DEFENSE', defenseType: def.defenseType, parryWith: def.parryWith, diceN: def.diceN };
  }
  if (phase === 'awaiting-attacker-bid' || phase === 'awaiting-defender-bid') {
    return { type: 'BID_MOVEMENT', amount: aiDecideBidMovement(state, unitId) };
  }
  if (phase === 'awaiting-carica') {
    return { type: 'CHOOSE_CARICA', amount: aiDecideCarica(state, unitId) };
  }
  return { type: 'END_TURN' };
}

function runSkirmishBattle(
  n: number,
  aiA: AiKind,
  aiB: AiKind,
  seed: number,
  presetSeed: number,
): { winner: 'A' | 'B' | 'draw' | 'timeout'; rounds: number; aliveA: number; aliveB: number; events: number } {
  const units = buildSkirmishUnits(n, presetSeed);
  let s = createInitialState({ units, board: { cols: 24, rows: 18 }, rngSeed: seed });
  s = reduce(s, { type: 'START_ROUND' });
  let safety = 6000;
  let events = 0;
  while (s.phase !== 'game-over' && safety-- > 0) {
    if (s.round > 200) break;
    const activeId = s.turnOrder[s.currentTurnIdx];
    if (!activeId) break;
    const u = s.units[activeId];
    if (!u) break;
    const ai = u.faction === 'A' ? aiA : aiB;
    let ev: GameEvent;
    if (s.phase === 'awaiting-defense') {
      const pa = s.pendingAction;
      if (!pa) { s = reduce(s, { type: 'END_TURN' }); continue; }
      const defUnit = s.units[pa.targetId];
      const aiDef = defUnit.faction === 'A' ? aiA : aiB;
      ev = aiDispatch(aiDef, s, pa.targetId, s.phase);
    } else if (s.phase === 'awaiting-defender-bid') {
      const mip = s.moveInProgress;
      if (!mip || !mip.defenderId) { s = reduce(s, { type: 'END_TURN' }); continue; }
      const defUnit = s.units[mip.defenderId];
      const aiDef = defUnit.faction === 'A' ? aiA : aiB;
      ev = aiDispatch(aiDef, s, mip.defenderId, s.phase);
    } else if (s.phase === 'resolving') {
      ev = { type: 'RESOLVE_COMBAT' };
    } else {
      ev = aiDispatch(ai, s, activeId, s.phase);
    }
    const prevPos = ev.type === 'MOVE' ? s.units[ev.unitId]?.position : undefined;
    s = reduce(s, ev);
    events++;
    if (ev.type === 'MOVE' && prevPos) {
      const after = s.units[ev.unitId];
      if (after && after.position.q === prevPos.q && after.position.r === prevPos.r && s.phase === 'choosing-action') {
        s = reduce(s, { type: 'END_TURN' });
        events++;
      }
    }
  }
  const aliveA = Object.values(s.units).filter((u) => u.alive && u.faction === 'A').length;
  const aliveB = Object.values(s.units).filter((u) => u.alive && u.faction === 'B').length;
  let winner: 'A' | 'B' | 'draw' | 'timeout' = s.winner ?? 'timeout';
  if (winner === 'timeout' || winner === 'draw') {
    if (aliveA > aliveB) winner = 'A';
    else if (aliveB > aliveA) winner = 'B';
  }
  return { winner, rounds: s.round, aliveA, aliveB, events };
}

function bench(n: number, aiA: AiKind, aiB: AiKind, k: number): { winA: number; winB: number; draws: number; to: number; avgRounds: number; avgMs: number } {
  let winA = 0, winB = 0, draws = 0, to = 0, totalRounds = 0;
  const t0 = Date.now();
  for (let i = 0; i < k; i++) {
    const r = runSkirmishBattle(n, aiA, aiB, 7000 + i * 13, i % 3);
    if (r.winner === 'A') winA++;
    else if (r.winner === 'B') winB++;
    else if (r.winner === 'draw') draws++;
    else to++;
    totalRounds += r.rounds;
  }
  const ms = Date.now() - t0;
  return { winA, winB, draws, to, avgRounds: totalRounds / k, avgMs: ms / k };
}

describe.skipIf(process.env.RUN_BENCH !== '1')('Sprint 3 Phase 3.0 — Baseline skirmish', () => {
  const N_GAMES = 30; // bilanciato tra rumore e tempo

  it('Skirmish 2v2: matrice WR Heuristic / Hard-lite / Hard', () => {
    const ais: AiKind[] = ['heuristic', 'hard-lite', 'hard'];
    // eslint-disable-next-line no-console
    console.log(`\n=== SKIRMISH 2v2 — ${N_GAMES} partite per matchup ===`);
    // eslint-disable-next-line no-console
    console.log(`${'A_ai'.padEnd(12)} vs ${'B_ai'.padEnd(12)}  WR_A   WR_B   draw  TO   avgRounds  avgMs`);
    for (const a of ais) {
      for (const b of ais) {
        const r = bench(2, a, b, N_GAMES);
        const wA = ((r.winA / N_GAMES) * 100).toFixed(0).padStart(3);
        const wB = ((r.winB / N_GAMES) * 100).toFixed(0).padStart(3);
        const dr = ((r.draws / N_GAMES) * 100).toFixed(0).padStart(3);
        const to = ((r.to / N_GAMES) * 100).toFixed(0).padStart(3);
        // eslint-disable-next-line no-console
        console.log(`${a.padEnd(12)} vs ${b.padEnd(12)}  ${wA}%  ${wB}%  ${dr}%  ${to}%  ${r.avgRounds.toFixed(1).padStart(7)}  ${r.avgMs.toFixed(0).padStart(5)}ms`);
      }
    }
    expect(true).toBe(true);
  }, 600000);

  it('Skirmish 3v3: matrice WR Heuristic / Hard-lite / Hard', () => {
    const ais: AiKind[] = ['heuristic', 'hard-lite', 'hard'];
    // eslint-disable-next-line no-console
    console.log(`\n=== SKIRMISH 3v3 — ${N_GAMES} partite per matchup ===`);
    // eslint-disable-next-line no-console
    console.log(`${'A_ai'.padEnd(12)} vs ${'B_ai'.padEnd(12)}  WR_A   WR_B   draw  TO   avgRounds  avgMs`);
    for (const a of ais) {
      for (const b of ais) {
        const r = bench(3, a, b, N_GAMES);
        const wA = ((r.winA / N_GAMES) * 100).toFixed(0).padStart(3);
        const wB = ((r.winB / N_GAMES) * 100).toFixed(0).padStart(3);
        const dr = ((r.draws / N_GAMES) * 100).toFixed(0).padStart(3);
        const to = ((r.to / N_GAMES) * 100).toFixed(0).padStart(3);
        // eslint-disable-next-line no-console
        console.log(`${a.padEnd(12)} vs ${b.padEnd(12)}  ${wA}%  ${wB}%  ${dr}%  ${to}%  ${r.avgRounds.toFixed(1).padStart(7)}  ${r.avgMs.toFixed(0).padStart(5)}ms`);
      }
    }
    expect(true).toBe(true);
  }, 900000);

  it('Skirmish 4v4: matrice WR Heuristic / Hard-lite / Hard', () => {
    const ais: AiKind[] = ['heuristic', 'hard-lite', 'hard'];
    // eslint-disable-next-line no-console
    console.log(`\n=== SKIRMISH 4v4 — ${N_GAMES} partite per matchup ===`);
    // eslint-disable-next-line no-console
    console.log(`${'A_ai'.padEnd(12)} vs ${'B_ai'.padEnd(12)}  WR_A   WR_B   draw  TO   avgRounds  avgMs`);
    for (const a of ais) {
      for (const b of ais) {
        const r = bench(4, a, b, N_GAMES);
        const wA = ((r.winA / N_GAMES) * 100).toFixed(0).padStart(3);
        const wB = ((r.winB / N_GAMES) * 100).toFixed(0).padStart(3);
        const dr = ((r.draws / N_GAMES) * 100).toFixed(0).padStart(3);
        const to = ((r.to / N_GAMES) * 100).toFixed(0).padStart(3);
        // eslint-disable-next-line no-console
        console.log(`${a.padEnd(12)} vs ${b.padEnd(12)}  ${wA}%  ${wB}%  ${dr}%  ${to}%  ${r.avgRounds.toFixed(1).padStart(7)}  ${r.avgMs.toFixed(0).padStart(5)}ms`);
      }
    }
    expect(true).toBe(true);
  }, 1200000);
});
