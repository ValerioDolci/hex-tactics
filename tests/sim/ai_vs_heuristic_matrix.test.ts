/**
 * Valutazione delle AI addestrate contro l'euristica (basicAi): matrice 7×7 preset, AI come A.
 * Gira solo a richiesta:  EVAL_N=20 EVAL_OUT=/tmp/eval.txt npx vitest run tests/sim/ai_vs_heuristic_matrix.test.ts
 * Misura del 12/12/2026 (N=20, 980 partite per modalità) in CHANGELOG-REGOLE.md.
 */
import { describe, it } from 'vitest';
import { writeFileSync } from 'fs';
import { runBattle, type AiMode } from '../../scripts/simulate';
import { PRESETS } from '@data/presets';
const N = Number(process.env.EVAL_N ?? 0);
describe('eval AI addestrate vs euristica', () => {
  it.skipIf(N === 0)('matrice 7×7, AI addestrata come A', () => {
    const out: string[] = [];
    for (const mode of ['hard', 'hard-lite', 'skirmish'] as AiMode[]) {
      let w = 0, l = 0, other = 0;
      const t0 = Date.now();
      for (const a of PRESETS) for (const b of PRESETS) for (let i = 0; i < N; i++) {
        const r = runBattle(a.id, b.id, 5000 + i * 31, 50, false, 19, { modeA: mode, modeB: 'heuristic' });
        if (r.winner === 'A') w++; else if (r.winner === 'B') l++; else other++;
      }
      out.push(`${mode} vs heuristic: W=${w} L=${l} altro=${other} WR=${(w / (w + l)).toFixed(3)} (${((Date.now() - t0) / 1000).toFixed(1)} s)`);
    }
    writeFileSync(process.env.EVAL_OUT ?? '/dev/null', out.join('\n') + '\n');
    console.log(out.join('\n'));
  }, 1800000);
});
