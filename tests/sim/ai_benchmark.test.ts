/**
 * Benchmark AI 1v1 post-fix sessione 2026-05-15 pomeriggio.
 * Confronta 30 partite/matchup × 9 matchup × 2 AI modes (heuristic vs hard).
 * Atteso: WR coerenti col baseline pre-fix (CLAUDE.md "Bilanciamento corrente").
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

function fmt(results: ReturnType<typeof bench>): string {
  const lines = ['matchup                       A_wr   B_wr  draw    TO'];
  for (const [k, s] of Object.entries(results)) {
    const wA = ((s.winsA / s.total) * 100).toFixed(0).padStart(4);
    const wB = ((s.winsB / s.total) * 100).toFixed(0).padStart(4);
    const dr = ((s.draws / s.total) * 100).toFixed(0).padStart(4);
    const to = ((s.to / s.total) * 100).toFixed(0).padStart(4);
    lines.push(`${k.padEnd(28)}  ${wA}%  ${wB}%  ${dr}%  ${to}%`);
  }
  return lines.join('\n');
}

describe.skipIf(process.env.RUN_BENCH !== '1')('AI benchmark post-fix', () => {
  it('Heuristic 1v1 (Easy AI baseline) — 30 battaglie/matchup', () => {
    const t0 = Date.now();
    const r = bench('heuristic', 'heuristic', 30);
    // eslint-disable-next-line no-console
    console.log(`\n=== HEURISTIC vs HEURISTIC (n=30, ~${Date.now() - t0}ms) ===\n${fmt(r)}\n`);
    expect(Object.keys(r).length).toBe(9);
  }, 60000);

  it('Hard 1v1 (Hard MLP distillato) — 30 battaglie/matchup', () => {
    const t0 = Date.now();
    const r = bench('hard', 'hard', 30);
    // eslint-disable-next-line no-console
    console.log(`\n=== HARD vs HARD (n=30, ~${Date.now() - t0}ms) ===\n${fmt(r)}\n`);
    expect(Object.keys(r).length).toBe(9);
  }, 120000);

  it('Hard vs Heuristic — 30 battaglie/matchup (Hard deve vincere mediamente)', () => {
    const t0 = Date.now();
    const r = bench('hard', 'heuristic', 30);
    // eslint-disable-next-line no-console
    console.log(`\n=== HARD vs HEURISTIC (n=30, ~${Date.now() - t0}ms) ===\n${fmt(r)}\n`);
    // Il preset arciere dovrebbe essere stomp di Hard (era documentato in DEEP_CFR_RESULTS)
    expect(Object.keys(r).length).toBe(9);
  }, 120000);
});
