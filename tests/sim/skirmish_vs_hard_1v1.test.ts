/**
 * Sprint 3 follow-up: il modello Skirmish (trained per NvN) come si comporta
 * in 1v1 vs Hard Full (master) e Hard-lite?
 *
 * Run: RUN_BENCH=1 npx vitest run tests/sim/skirmish_vs_hard_1v1.test.ts
 */
import { describe, it, expect } from 'vitest';
import { runBattle, type AiMode } from '../../scripts/simulate';

const PRESETS = ['spadaccino', 'arciere', 'tank'] as const;

function bench(modeA: AiMode, modeB: AiMode, n: number) {
  const results: Record<string, { winsA: number; winsB: number; draws: number; to: number; total: number }> = {};
  for (const a of PRESETS) {
    for (const b of PRESETS) {
      const key = `${a} vs ${b}`;
      const stats = { winsA: 0, winsB: 0, draws: 0, to: 0, total: 0 };
      for (let i = 0; i < n; i++) {
        const r = runBattle(a, b, 5000 + i, 50, false, 19, { modeA, modeB });
        if (r.winner === 'A') stats.winsA++;
        else if (r.winner === 'B') stats.winsB++;
        else if (r.winner === 'draw') stats.draws++;
        else stats.to++;
        stats.total++;
      }
      results[key] = stats;
    }
  }
  return results;
}

function fmt(results: ReturnType<typeof bench>, modeA: string, modeB: string): string {
  let total = { winsA: 0, winsB: 0, draws: 0, to: 0, total: 0 };
  const lines = [`matchup                       A_wr   B_wr  draw    TO`];
  for (const [k, s] of Object.entries(results)) {
    const wA = ((s.winsA / s.total) * 100).toFixed(0).padStart(4);
    const wB = ((s.winsB / s.total) * 100).toFixed(0).padStart(4);
    const dr = ((s.draws / s.total) * 100).toFixed(0).padStart(4);
    const to = ((s.to / s.total) * 100).toFixed(0).padStart(4);
    lines.push(`${k.padEnd(28)}  ${wA}%  ${wB}%  ${dr}%  ${to}%`);
    total.winsA += s.winsA; total.winsB += s.winsB; total.draws += s.draws; total.to += s.to; total.total += s.total;
  }
  const wA = ((total.winsA / total.total) * 100).toFixed(0).padStart(4);
  const wB = ((total.winsB / total.total) * 100).toFixed(0).padStart(4);
  const dr = ((total.draws / total.total) * 100).toFixed(0).padStart(4);
  const to = ((total.to / total.total) * 100).toFixed(0).padStart(4);
  lines.push(`${'TOTAL ('+modeA+' vs '+modeB+')'.padEnd(28)}  ${wA}%  ${wB}%  ${dr}%  ${to}%`);
  return lines.join('\n');
}

describe.skipIf(process.env.RUN_BENCH !== '1')('Skirmish AI vs Hard in 1v1', () => {
  const N_GAMES = 30;

  it('Skirmish vs Hard Full', () => {
    const t0 = Date.now();
    const r = bench('skirmish', 'hard', N_GAMES);
    // eslint-disable-next-line no-console
    console.log(`\n=== SKIRMISH(A) vs HARD FULL(B) — ${N_GAMES} partite/matchup, ~${Date.now() - t0}ms ===`);
    // eslint-disable-next-line no-console
    console.log(fmt(r, 'skirmish', 'hard'));
    expect(Object.keys(r).length).toBe(9);
  }, 300000);

  it('Hard Full vs Skirmish', () => {
    const t0 = Date.now();
    const r = bench('hard', 'skirmish', N_GAMES);
    // eslint-disable-next-line no-console
    console.log(`\n=== HARD FULL(A) vs SKIRMISH(B) — ${N_GAMES} partite/matchup, ~${Date.now() - t0}ms ===`);
    // eslint-disable-next-line no-console
    console.log(fmt(r, 'hard', 'skirmish'));
    expect(Object.keys(r).length).toBe(9);
  }, 300000);

  it('Skirmish vs Heuristic', () => {
    const t0 = Date.now();
    const r = bench('skirmish', 'heuristic', N_GAMES);
    // eslint-disable-next-line no-console
    console.log(`\n=== SKIRMISH(A) vs HEURISTIC(B) — ${N_GAMES} partite/matchup, ~${Date.now() - t0}ms ===`);
    // eslint-disable-next-line no-console
    console.log(fmt(r, 'skirmish', 'heuristic'));
    expect(Object.keys(r).length).toBe(9);
  }, 300000);

  it('Skirmish mirror (sanity)', () => {
    const t0 = Date.now();
    const r = bench('skirmish', 'skirmish', N_GAMES);
    // eslint-disable-next-line no-console
    console.log(`\n=== SKIRMISH(A) vs SKIRMISH(B) MIRROR — ${N_GAMES} partite/matchup, ~${Date.now() - t0}ms ===`);
    // eslint-disable-next-line no-console
    console.log(fmt(r, 'skirmish', 'skirmish'));
    expect(Object.keys(r).length).toBe(9);
  }, 300000);
});
