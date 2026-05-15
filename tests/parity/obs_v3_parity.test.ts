/**
 * Parità TS↔Python per obs V3 (Sprint 3 Phase 3.1).
 *
 * Carica `obs_v3_golden.json` (32 stati casuali, dump da Python) e verifica
 * che il TS produca le stesse 118 features con tolleranza ε=1e-5.
 *
 * Garantisce che il modello distillato in Python (training) e l'inference TS
 * (game) vedano gli stessi vettori, condizione necessaria per integrazione.
 */
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'fs';
import { resolve } from 'path';
import { createInitialState } from '@core/state';
import { unitFromPreset, getPreset } from '@data/presets';
import { offsetToAxial } from '@core/hex/coords';
import { buildObsV3, N_FEATURES_TOTAL_V3 } from '@ai/obsFeaturesV3';
import { Unit, FactionId } from '@entities/Unit';

interface UnitDump {
  id: string;
  faction: FactionId;
  preset_id: string;
  position_q: number;
  position_r: number;
  hp: number;
  slancio: number;
  impeto: number;
  dadi_azione: number;
  weapon_loaded: boolean;
  alive: boolean;
}

interface Scenario {
  n_per_side: number;
  seed: number;
  agent_unit_id: string;
  agent_enemy_id: string | null;
  obs: number[];
  units: UnitDump[];
  rng_seed: number;
}

const GOLDEN_PATH = resolve(__dirname, 'obs_v3_golden.json');

function rebuildState(s: Scenario) {
  // Reconstruct units from dump (preset + position + override stato dinamico)
  const units: Unit[] = s.units.map((ud) => {
    const preset = getPreset(ud.preset_id);
    if (!preset) throw new Error(`preset ${ud.preset_id} non trovato`);
    const u = unitFromPreset(preset, ud.faction, { q: ud.position_q, r: ud.position_r });
    u.id = ud.id;
    u.hp = ud.hp;
    u.slancio = ud.slancio;
    u.impeto = ud.impeto;
    u.dadiAzione = ud.dadi_azione;
    u.weaponLoaded = ud.weapon_loaded;
    u.alive = ud.alive;
    return u;
  });
  // createInitialState fa applyInitialSlancio (modifica slancio/impeto), quindi
  // dopo lo creo, sovrascrivo con lo stato dumpato per matchare Python.
  let state = createInitialState({ units, board: { cols: 24, rows: 14 }, rngSeed: s.rng_seed });
  // Override unit state post-applyInitialSlancio per matching deterministico
  for (const ud of s.units) {
    const u = state.units[ud.id];
    if (u) {
      u.hp = ud.hp;
      u.slancio = ud.slancio;
      u.impeto = ud.impeto;
      u.dadiAzione = ud.dadi_azione;
      u.weaponLoaded = ud.weapon_loaded;
      u.alive = ud.alive;
    }
  }
  return state;
}

describe('obs V3 — parità TS↔Python', () => {
  const golden: Scenario[] = JSON.parse(readFileSync(GOLDEN_PATH, 'utf8'));

  it(`carica ${golden.length} scenari golden`, () => {
    expect(golden.length).toBeGreaterThan(20);
  });

  it(`tutti gli obs sono lunghi ${N_FEATURES_TOTAL_V3}`, () => {
    for (const s of golden) {
      expect(s.obs.length).toBe(N_FEATURES_TOTAL_V3);
    }
  });

  it('parità entro ε=1e-5 per ogni scenario', () => {
    let totalChecked = 0;
    let mismatches: Array<{ scenarioIdx: number; featureIdx: number; tsVal: number; pyVal: number; delta: number }> = [];
    for (let si = 0; si < golden.length; si++) {
      const s = golden[si];
      const state = rebuildState(s);
      const obsTs = buildObsV3(state, {
        agentFaction: 'A' as FactionId,
        agentUnitId: s.agent_unit_id,
        agentEnemyId: s.agent_enemy_id ?? undefined,
        enforceSimultaneousPrivacy: true,
      });
      expect(obsTs.length).toBe(N_FEATURES_TOTAL_V3);
      for (let i = 0; i < N_FEATURES_TOTAL_V3; i++) {
        totalChecked++;
        const delta = Math.abs(obsTs[i] - s.obs[i]);
        if (delta > 1e-5) {
          mismatches.push({ scenarioIdx: si, featureIdx: i, tsVal: obsTs[i], pyVal: s.obs[i], delta });
        }
      }
    }
    if (mismatches.length > 0) {
      // eslint-disable-next-line no-console
      console.log(`\nMismatch trovati: ${mismatches.length}/${totalChecked} confronti`);
      for (const m of mismatches.slice(0, 20)) {
        // eslint-disable-next-line no-console
        console.log(`  scenario[${m.scenarioIdx}] feat[${m.featureIdx}]  TS=${m.tsVal.toFixed(6)}  PY=${m.pyVal.toFixed(6)}  Δ=${m.delta.toFixed(6)}`);
      }
    }
    expect(mismatches.length).toBe(0);
  });
});
