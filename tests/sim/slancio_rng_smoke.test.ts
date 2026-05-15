import { describe, it, expect } from 'vitest';
import { createInitialState } from '@core/state';
import { reduce } from '@core/reducer';
import { unitFromPreset, PRESETS } from '@data/presets';
import { offsetToAxial } from '@core/hex/coords';
import { getImpedimentTotal, countFlatBonuses, makeSlancioContext, countMaxDiceExtra, countForcedExtraDice } from '@core/stats';

describe('IMPETO_TRANSFER — path roll-then-transfer (umano)', () => {
  it('START_TURN deferTransfer=true rolla e va in awaiting-impeto-transfer; IMPETO_TRANSFER applica e trasferisce esattamente il transfer richiesto fino al cap reale', () => {
    const spec = PRESETS.find((p) => p.id === 'spadaccino')!;
    const a = unitFromPreset(spec, 'A', offsetToAxial({ col: 2, row: 7 }));
    const b = unitFromPreset(spec, 'B', offsetToAxial({ col: 21, row: 7 }));
    let state = createInitialState({
      units: [a, b],
      board: { cols: 24, rows: 14 },
      rngSeed: 999_999,
    });
    state = reduce(state, { type: 'START_ROUND' });
    const uid = state.turnOrder[state.currentTurnIdx];
    const impetoBefore = state.units[uid].impeto;
    const slancioBefore = state.units[uid].slancio;

    // Path B: deferTransfer=true → rolla, dovrebbe entrare in awaiting-impeto-transfer
    state = reduce(state, { type: 'START_TURN', slancioDice: 1, deferTransfer: true });
    expect(state.phase).toBe('awaiting-impeto-transfer');
    const slancioRolled = state.units[uid].slancio;
    const impetoAfterRoll = state.units[uid].impeto;
    // Slancio rollato deve essere in [3, 9] per spadaccino 1d (1d6 + 2 + 1, imp 0)
    expect(slancioRolled).toBeGreaterThanOrEqual(3);
    expect(slancioRolled).toBeLessThanOrEqual(9);
    // Impeto è cresciuto col vecchio slancio (slancio→impeto)
    expect(impetoAfterRoll).toBe(impetoBefore + slancioBefore);

    // Transfer: chiedo 100 (esagerato) → dev'essere troncato a min(impeto, headroom)
    state = reduce(state, { type: 'IMPETO_TRANSFER', amount: 100 });
    expect(state.phase).toBe('choosing-action');
    const slancioAfter = state.units[uid].slancio;
    const impetoAfter = state.units[uid].impeto;
    // Lo slancio finale non può eccedere il maxRoll teorico (15 per spadaccino base)
    // E la somma slancio+impeto è conservata (transfer 1:1)
    expect(slancioAfter + impetoAfter).toBe(slancioRolled + impetoAfterRoll);
    expect(slancioAfter).toBeGreaterThanOrEqual(slancioRolled);
    expect(slancioAfter).toBeLessThanOrEqual(15); // getMaxSlancioRoll spadaccino
  });

  it('START_TURN senza deferTransfer (back-compat) va direttamente in choosing-action', () => {
    const spec = PRESETS.find((p) => p.id === 'spadaccino')!;
    const a = unitFromPreset(spec, 'A', offsetToAxial({ col: 2, row: 7 }));
    const b = unitFromPreset(spec, 'B', offsetToAxial({ col: 21, row: 7 }));
    let state = createInitialState({
      units: [a, b],
      board: { cols: 24, rows: 14 },
      rngSeed: 12345,
    });
    state = reduce(state, { type: 'START_ROUND' });
    state = reduce(state, { type: 'START_TURN', slancioDice: 2 });
    expect(state.phase).toBe('choosing-action');
  });
});

describe('slancio rng — variance per preset', () => {
  for (const spec of PRESETS) {
    it(`preset=${spec.id} should have variance in slancio across rounds`, () => {
      const a = unitFromPreset(spec, 'A', offsetToAxial({ col: 2, row: 7 }));
      const b = unitFromPreset(spec, 'B', offsetToAxial({ col: 21, row: 7 }));
      const ctx = makeSlancioContext();
      const imp = getImpedimentTotal(a);
      const flat = countFlatBonuses(a.skills, ctx);
      const maxExtra = countMaxDiceExtra(a.skills, ctx);
      const forced = countForcedExtraDice(a.skills, ctx);
      console.log(
        `[${spec.id}] imp=${imp} flatBonus=${flat} maxDiceExtra=${maxExtra} forcedDice=${forced} → ` +
        `slancio formula: max(0, ${2}d6+${forced > 0 ? '+'+forced+'d' : ''} − ${imp}) + (2 + ${flat})`,
      );
      let state = createInitialState({
        units: [a, b],
        board: { cols: 24, rows: 14 },
        rngSeed: 12345 + spec.id.charCodeAt(0),
      });
      const idA = a.id;
      const slancios: number[] = [];
      for (let r = 0; r < 8; r++) {
        state = reduce(state, { type: 'START_ROUND' });
        for (let i = 0; i < state.turnOrder.length; i++) {
          const uid = state.turnOrder[state.currentTurnIdx];
          state = reduce(state, { type: 'START_TURN', slancioDice: 2 });
          if (uid === idA) {
            slancios.push(state.units[idA].slancio);
          }
          state = reduce(state, { type: 'END_TURN' });
        }
      }
      const distinct = new Set(slancios);
      console.log(`[${spec.id}] slancio values:`, slancios, 'distinct:', distinct.size);
      // Should have at least 3 different values across 8 rolls (else suspect bug)
      expect(distinct.size).toBeGreaterThan(2);
    });
  }
});
