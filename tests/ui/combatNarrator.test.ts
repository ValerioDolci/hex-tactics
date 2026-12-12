/**
 * Smoke test del combat narrator — verifica che per ogni famiglia di evento
 * generi una stringa non vuota nel tono atteso. Non valida la qualità letteraria
 * (quella si tara a vista), ma cattura regressioni tipo "evento muto".
 */
import { describe, it, expect } from 'vitest';
import { createInitialState } from '@core/state';
import { reduce } from '@core/reducer';
import { unitFromPreset, getPreset } from '@data/presets';
import { narrate } from '@ui/combatNarrator';
import { GameEvent } from '@core/events';

function setup() {
  const a = unitFromPreset(getPreset('arciere')!, 'A', { q: 0, r: 0 }, 'Arciere');
  a.id = 'A';
  const b = unitFromPreset(getPreset('tank')!, 'B', { q: 4, r: 0 }, 'Tank');
  b.id = 'B';
  return createInitialState({ units: [a, b], board: { cols: 24, rows: 18 }, rngSeed: 42 });
}

describe('combatNarrator', () => {
  it('narra START_ROUND iniziale (prende l\'iniziativa)', () => {
    const prev = setup();
    const curr = reduce(prev, { type: 'START_ROUND' });
    const line = narrate({ prev, curr, event: { type: 'START_ROUND' } });
    expect(line).not.toBeNull();
    expect(line!.tone).toBe('initiative');
    expect(line!.text.length).toBeGreaterThan(5);
    // eslint-disable-next-line no-console
    console.log(`  [start-round] ${line!.text}`);
  });

  it('narra RELOAD per arco', () => {
    const prev = setup();
    let s = reduce(prev, { type: 'START_ROUND' });
    s = { ...s, units: { ...s.units, A: { ...s.units['A'], weaponLoaded: false, slancio: 12 } } };
    // Force A first
    s = { ...s, turnOrder: ['A', 'B'], currentTurnIdx: 0, phase: 'turn-start' };
    s = reduce(s, { type: 'START_TURN', slancioDice: 2 });
    const before = s;
    const after = reduce(s, { type: 'RELOAD', unitId: 'A', diceN: 1 });
    const line = narrate({ prev: before, curr: after, event: { type: 'RELOAD', unitId: 'A', diceN: 1 } });
    expect(line).not.toBeNull();
    expect(line!.text).toMatch(/arco|corda|faretra/i);
    // eslint-disable-next-line no-console
    console.log(`  [reload-bow] ${line!.text}`);
  });

  it('narra MOVE avvicinamento', () => {
    const prev = setup();
    let s = reduce(prev, { type: 'START_ROUND' });
    s = { ...s, turnOrder: ['A', 'B'], currentTurnIdx: 0, phase: 'turn-start' };
    s = reduce(s, { type: 'START_TURN', slancioDice: 2 });
    const before = s;
    const target = { q: 1, r: 0 };
    const after = reduce(s, { type: 'MOVE', unitId: 'A', targetHex: target });
    const line = narrate({ prev: before, curr: after, event: { type: 'MOVE', unitId: 'A', targetHex: target } });
    // Può essere null se il move è bloccato/contestato; se invece c'è movimento, deve narrare
    if (line !== null) {
      expect(line.text.length).toBeGreaterThan(5);
      // eslint-disable-next-line no-console
      console.log(`  [move-approach] ${line.text}`);
    }
  });

  it('non narra eventi sub-step (CHOOSE_DEFENSE, CHOOSE_ATTACKER_DICE)', () => {
    const prev = setup();
    const curr = prev;
    const noisy: any = { type: 'CHOOSE_DEFENSE', defenseType: 'dodge', diceN: 2 };
    const line = narrate({ prev, curr, event: noisy });
    expect(line).toBeNull();
  });

  it('narra RESOLVE_COMBAT ranged hit (arco, magnitudo > 0)', () => {
    const prev = setup();
    let s = reduce(prev, { type: 'START_ROUND' });
    s = { ...s, turnOrder: ['A', 'B'], currentTurnIdx: 0, phase: 'turn-start' };
    s = reduce(s, { type: 'START_TURN', slancioDice: 2 });
    // D-064: il motore ora rifiuta il tiro con l'arco scarico (gli archi partono scarichi, D-057):
    // per provare il narratore del colpo a distanza l'arco va caricato.
    s = { ...s, units: { ...s.units, A: { ...s.units.A!, weaponLoaded: true } } };
    // setup ranged attack
    s = reduce(s, {
      type: 'DECLARE_ATTACK',
      attackerId: 'A',
      targetId: 'B',
      weaponId: 'arco_lungo',
      attackModeIdx: 0,
      chosenStat: 'agilità',
      isRanged: true,
    });
    s = reduce(s, { type: 'CHOOSE_ATTACKER_DICE', diceN: 2 });
    const before = s;
    const after = reduce(s, { type: 'RESOLVE_COMBAT' });
    const line = narrate({ prev: before, curr: after, event: { type: 'RESOLVE_COMBAT' } });
    expect(line).not.toBeNull();
    expect(line!.text.length).toBeGreaterThan(10);
    expect(['hit', 'miss'].includes(line!.tone)).toBe(true);
    // eslint-disable-next-line no-console
    console.log(`  [resolve-ranged] tone=${line!.tone} → ${line!.text}`);
  });

  it('determinismo: stesso seed = stessa narrazione', () => {
    const prev = setup();
    const curr = reduce(prev, { type: 'START_ROUND' });
    const a = narrate({ prev, curr, event: { type: 'START_ROUND' } });
    const b = narrate({ prev, curr, event: { type: 'START_ROUND' } });
    expect(a?.text).toBe(b?.text);
  });

  // ===========================================================================
  // B4-B7: condizioni di selezione legate a residual / dadi tirati
  // Helper per costruire stati artificiali con lastResolution iniettato.
  // ===========================================================================

  /**
   * Costruisce coppia (prev, curr) per testare narrateResolve.
   * IMPORTANTE: il narrator legge `prev.pendingAction` (non curr) — quindi la
   * pendingAction va settata in prev. lastResolution invece va in curr.
   */
  function withResolution(base: ReturnType<typeof setup>, lr: NonNullable<ReturnType<typeof setup>['lastResolution']>, pendingAction?: any) {
    const prev: any = { ...base, pendingAction: pendingAction ?? base.pendingAction };
    const curr: any = { ...prev, lastResolution: lr };
    return { prev, curr };
  }
  function makeLR(overrides: Partial<NonNullable<ReturnType<typeof setup>['lastResolution']>>): NonNullable<ReturnType<typeof setup>['lastResolution']> {
    return {
      attackerName: 'A', attackerDice: [3, 4], attackerVariable: 7, attackerFixed: 2, attackerTotal: 9,
      defenderName: 'B', defenderDice: [], defenderFixed: 0, defenderTotal: 0,
      isRanged: false, defenseType: 'none',
      residual: 9, hit: true, rawDamage: 9, effectiveDamage: 9,
      ...overrides,
    };
  }
  const PA_MELEE_SPADA = { attackerId: 'A', targetId: 'B', weaponId: 'spada', attackModeIdx: 0, isRanged: false } as any;
  const PA_RANGED_ARCO = { attackerId: 'A', targetId: 'B', weaponId: 'arco_lungo', attackModeIdx: 0, isRanged: true } as any;

  it('B4: schivata stretta (residual=-1) usa pool NARROW', () => {
    const { prev, curr } = withResolution(setup(), makeLR({
      defenseType: 'dodge', residual: -1, hit: false, rawDamage: 0, effectiveDamage: 0,
    }), PA_MELEE_SPADA);
    const line = narrate({ prev, curr, event: { type: 'RESOLVE_COMBAT' } });
    expect(line).not.toBeNull();
    expect(line!.text).toMatch(/soffio|capello|ultimo|dito|all'ultimo/);
    // eslint-disable-next-line no-console
    console.log(`  [dodge-narrow] ${line!.text}`);
  });

  it('B4: schivata larga (residual=-12) usa pool WIDE', () => {
    const { prev, curr } = withResolution(setup(), makeLR({
      defenseType: 'dodge', residual: -12, hit: false, rawDamage: 0, effectiveDamage: 0,
    }), PA_MELEE_SPADA);
    const line = narrate({ prev, curr, event: { type: 'RESOLVE_COMBAT' } });
    expect(line).not.toBeNull();
    expect(line!.text).toMatch(/calma|lontano|basta|guarda|sala|esercizio|cede prima|neanche tanto|fuori bersaglio/);
    // eslint-disable-next-line no-console
    console.log(`  [dodge-wide] ${line!.text}`);
  });

  it('B4: HIT stretto in RANGED (residual=2) cita "passa per un dito/capello"', () => {
    // HIT_NARROW/WIDE sono attivi solo per ranged hit (margine reale rispetto a difese
    // passive). In mischia con difesa attiva il margine è implicito nei pool PARTIAL.
    const { prev, curr } = withResolution(setup(), makeLR({
      isRanged: true, defenseType: 'none', residual: 2, hit: true, rawDamage: 5, effectiveDamage: 5,
    }), PA_RANGED_ARCO);
    const line = narrate({ prev, curr, event: { type: 'RESOLVE_COMBAT' } });
    expect(line).not.toBeNull();
    expect(line!.text).toMatch(/per un dito|per un capello|cede di un soffio|cede appena|trova il varco/);
    // eslint-disable-next-line no-console
    console.log(`  [hit-narrow-ranged] ${line!.text}`);
  });

  it('B4: HIT netto in RANGED (residual=12) cita pool WIDE', () => {
    const { prev, curr } = withResolution(setup(), makeLR({
      isRanged: true, defenseType: 'none', residual: 12, hit: true, rawDamage: 8, effectiveDamage: 8,
    }), PA_RANGED_ARCO);
    const line = narrate({ prev, curr, event: { type: 'RESOLVE_COMBAT' } });
    expect(line).not.toBeNull();
    expect(line!.text).toMatch(/non basta|di netto|come carta|nessuna difesa/);
    // eslint-disable-next-line no-console
    console.log(`  [hit-wide-ranged] ${line!.text}`);
  });

  it('B5: tutti 6 sui dadi attaccante = marker LUCKY', () => {
    const { prev, curr } = withResolution(setup(), makeLR({
      attackerDice: [6, 6], attackerVariable: 12, attackerTotal: 14,
      defenseType: 'none', residual: 14, hit: true, rawDamage: 10, effectiveDamage: 10,
    }), PA_MELEE_SPADA);
    const line = narrate({ prev, curr, event: { type: 'RESOLVE_COMBAT' } });
    expect(line).not.toBeNull();
    expect(line!.text).toMatch(/cantano|grazia|si scrive|guidato/);
    // eslint-disable-next-line no-console
    console.log(`  [lucky-atk] ${line!.text}`);
  });

  it('B6: ranged miss con tutti 1 sui dadi = DOOMED + tiro corto', () => {
    const { prev, curr } = withResolution(setup(), makeLR({
      isRanged: true, attackerDice: [1, 1], attackerVariable: 2, attackerTotal: 4,
      hit: false, rawDamage: 0, effectiveDamage: 0,
    }), PA_RANGED_ARCO);
    const line = narrate({ prev, curr, event: { type: 'RESOLVE_COMBAT' } });
    expect(line).not.toBeNull();
    expect(line!.text).toMatch(/tradisce|inciampa|sbaglia|cadere/);
    // eslint-disable-next-line no-console
    console.log(`  [doomed-ranged] ${line!.text}`);
  });

  it('B6: ranged miss con tirata buona ma neutralizzato = DEFENDED', () => {
    // attackerVariable=11 (alta) ma attackerTotal=3 (crollato dai malus distanza/scudo/RD)
    const { prev, curr } = withResolution(setup(), makeLR({
      isRanged: true, attackerDice: [5, 6], attackerVariable: 11, attackerTotal: 3,
      hit: false, rawDamage: 0, effectiveDamage: 0,
    }), PA_RANGED_ARCO);
    const line = narrate({ prev, curr, event: { type: 'RESOLVE_COMBAT' } });
    expect(line).not.toBeNull();
    expect(line!.text).toMatch(/copre|aspettava|fuori|non lascia|non si lascia/);
    // eslint-disable-next-line no-console
    console.log(`  [ranged-defended] ${line!.text}`);
  });

  it('B6: ranged miss con tirata buona ma totale ≤ 0 = FAR (annullato dalla distanza)', () => {
    const { prev, curr } = withResolution(setup(), makeLR({
      isRanged: true, attackerDice: [5, 6], attackerVariable: 11, attackerTotal: -2,
      hit: false, rawDamage: 0, effectiveDamage: 0,
    }), PA_RANGED_ARCO);
    const line = narrate({ prev, curr, event: { type: 'RESOLVE_COMBAT' } });
    expect(line).not.toBeNull();
    expect(line!.text).toMatch(/spossata|distanza|esaurisce|in volo|senza forza/);
    // eslint-disable-next-line no-console
    console.log(`  [ranged-far] ${line!.text}`);
  });

  it('B7: armor absorb pesante (residual ≥ 10, effective=0) usa ARMOR_ABSORB_HEAVY', () => {
    const { prev, curr } = withResolution(setup(), makeLR({
      defenseType: 'none', residual: 12, hit: true, rawDamage: 12, effectiveDamage: 0,
    }), PA_MELEE_SPADA);
    const line = narrate({ prev, curr, event: { type: 'RESOLVE_COMBAT' } });
    expect(line).not.toBeNull();
    expect(line!.text).toMatch(/miracolo|cavallo|salva|avrebbe steso|tiene a fatica/);
    // eslint-disable-next-line no-console
    console.log(`  [armor-heavy] ${line!.text}`);
  });

  it('C: TIE_PERFECT su schivata (residual=0) usa pool dedicato', () => {
    const { prev, curr } = withResolution(setup(), makeLR({
      defenseType: 'dodge', residual: 0, hit: false, rawDamage: 0, effectiveDamage: 0,
    }), PA_MELEE_SPADA);
    const line = narrate({ prev, curr, event: { type: 'RESOLVE_COMBAT' } });
    expect(line).not.toBeNull();
    expect(line!.text).toMatch(/esattamente|si annullano|prende le misure/);
    // eslint-disable-next-line no-console
    console.log(`  [tie-perfect-dodge] ${line!.text}`);
  });

  it('C: TIE_PERFECT su parata (residual=0)', () => {
    const { prev, curr } = withResolution(setup(), makeLR({
      defenseType: 'parry', residual: 0, hit: false, rawDamage: 0, effectiveDamage: 0,
    }), PA_MELEE_SPADA);
    const line = narrate({ prev, curr, event: { type: 'RESOLVE_COMBAT' } });
    expect(line).not.toBeNull();
    expect(line!.text).toMatch(/ferro contro ferro|lama esatta|equilibrio/);
    // eslint-disable-next-line no-console
    console.log(`  [tie-perfect-parry] ${line!.text}`);
  });

  it('C: FIRST_BLOOD prepend al primo colpo che ferisce', () => {
    // Setup base (tutte le unit a hp=hpMax) → curr con B che ha perso 5 HP
    const base = setup();
    const { prev, curr } = withResolution(base, makeLR({
      defenseType: 'none', residual: 5, hit: true, rawDamage: 5, effectiveDamage: 5,
    }), PA_MELEE_SPADA);
    // Forza il calo HP nel curr
    const tgt = curr.units['B'];
    curr.units = { ...curr.units, B: { ...tgt, hp: tgt.hpMax - 5 } };
    const line = narrate({ prev, curr, event: { type: 'RESOLVE_COMBAT' } });
    expect(line).not.toBeNull();
    expect(line!.text).toMatch(/primo sangue|prima ferita|primo segno|si apre col sangue/i);
    // eslint-disable-next-line no-console
    console.log(`  [first-blood] ${line!.text}`);
  });

  it('C: HP_CRITICAL appende quando il difensore scende sotto 1/4 HP', () => {
    // prev: B ha 10/20 HP (sopra soglia 5). curr: B ha 4/20 HP (sotto soglia, vivo).
    const base = setup();
    const prevB = { ...base.units['B'], hp: 10 };
    const baseWithDamagedB: any = { ...base, units: { ...base.units, B: prevB } };
    const { prev, curr } = withResolution(baseWithDamagedB, makeLR({
      defenseType: 'none', residual: 6, hit: true, rawDamage: 6, effectiveDamage: 6,
    }), PA_MELEE_SPADA);
    // curr: B scende a 4 HP (sotto 5 = 20/4)
    curr.units = { ...curr.units, B: { ...prevB, hp: 4 } };
    const line = narrate({ prev, curr, event: { type: 'RESOLVE_COMBAT' } });
    expect(line).not.toBeNull();
    expect(line!.text).toMatch(/barcolla|ginocchia|fiato|forze cedono|sfuggire|gambe/i);
    // eslint-disable-next-line no-console
    console.log(`  [hp-critical] ${line!.text}`);
  });

  it('C: FINISHING_BLOW prepend quando il colpo fatale colpisce un nemico già a ≤ 1/4 HP', () => {
    // prev: B ha 3/20 HP (sotto soglia 5). curr: B ha 0 HP, alive=false.
    const base = setup();
    const prevB = { ...base.units['B'], hp: 3 };
    const baseDamagedB: any = { ...base, units: { ...base.units, B: prevB } };
    const { prev, curr } = withResolution(baseDamagedB, makeLR({
      defenseType: 'none', residual: 5, hit: true, rawDamage: 3, effectiveDamage: 3,
    }), PA_MELEE_SPADA);
    curr.units = { ...curr.units, B: { ...prevB, hp: 0, alive: false } };
    const line = narrate({ prev, curr, event: { type: 'RESOLVE_COMBAT' } });
    expect(line).not.toBeNull();
    expect(line!.tone).toBe('death');
    // L'opening deve essere il FINISHING_BLOW invece del template categoria
    expect(line!.text).toMatch(/chiude il duello|colpo finale|colpo che decide|che chiude tutto|sente il duello finire/i);
    // eslint-disable-next-line no-console
    console.log(`  [finishing-blow] ${line!.text}`);
  });

  it('C: magnitude HP-relativa bumpa di 2 livelli quando dmg ≥ 75% HP rimasti', () => {
    // prev: B ha 5 HP. dmg=4 → assoluto 'wound', ratio 0.8 → bumpato a 'savage'
    const base = setup();
    const prevB = { ...base.units['B'], hp: 5 };
    const baseDamagedB: any = { ...base, units: { ...base.units, B: prevB } };
    const { prev, curr } = withResolution(baseDamagedB, makeLR({
      isRanged: true, defenseType: 'none', residual: 4, hit: true, rawDamage: 4, effectiveDamage: 4,
    }), PA_RANGED_ARCO);
    curr.units = { ...curr.units, B: { ...prevB, hp: 1 } };
    const line = narrate({ prev, curr, event: { type: 'RESOLVE_COMBAT' } });
    expect(line).not.toBeNull();
    // Pool 'savage' di archi: "spegne tutto", "maestro d'arco", "trapassa la maglia, esce dietro", "decide tutto"
    expect(line!.text).toMatch(/spegne tutto|maestro|esce dietro|decide tutto/i);
    // eslint-disable-next-line no-console
    console.log(`  [mag-relative-bump] ${line!.text}`);
  });

  it('C: markers popolati per first-blood/hp-critical/finishing-blow/lucky/doomed', () => {
    const base = setup();
    // Test 1: first-blood marker
    const baseFresh: any = base;
    {
      const { prev, curr } = withResolution(baseFresh, makeLR({
        defenseType: 'none', residual: 5, hit: true, rawDamage: 5, effectiveDamage: 5,
      }), PA_MELEE_SPADA);
      curr.units = { ...curr.units, B: { ...curr.units['B'], hp: curr.units['B'].hpMax - 5 } };
      const line = narrate({ prev, curr, event: { type: 'RESOLVE_COMBAT' } });
      expect(line!.markers).toContain('first-blood');
    }
    // Test 2: hp-critical marker
    {
      const prevB = { ...base.units['B'], hp: 10 };
      const baseDamaged: any = { ...base, units: { ...base.units, B: prevB } };
      const { prev, curr } = withResolution(baseDamaged, makeLR({
        defenseType: 'none', residual: 6, hit: true, rawDamage: 6, effectiveDamage: 6,
      }), PA_MELEE_SPADA);
      curr.units = { ...curr.units, B: { ...prevB, hp: 4 } };
      const line = narrate({ prev, curr, event: { type: 'RESOLVE_COMBAT' } });
      expect(line!.markers).toContain('hp-critical');
    }
    // Test 3: finishing-blow marker
    {
      const prevB = { ...base.units['B'], hp: 3 };
      const baseDamaged: any = { ...base, units: { ...base.units, B: prevB } };
      const { prev, curr } = withResolution(baseDamaged, makeLR({
        defenseType: 'none', residual: 5, hit: true, rawDamage: 3, effectiveDamage: 3,
      }), PA_MELEE_SPADA);
      curr.units = { ...curr.units, B: { ...prevB, hp: 0, alive: false } };
      const line = narrate({ prev, curr, event: { type: 'RESOLVE_COMBAT' } });
      expect(line!.markers).toContain('finishing-blow');
    }
    // Test 4: lucky marker
    {
      const { prev, curr } = withResolution(base, makeLR({
        attackerDice: [6, 6], attackerVariable: 12, attackerTotal: 14,
        defenseType: 'none', residual: 14, hit: true, rawDamage: 10, effectiveDamage: 10,
      }), PA_MELEE_SPADA);
      const line = narrate({ prev, curr, event: { type: 'RESOLVE_COMBAT' } });
      expect(line!.markers).toContain('lucky');
    }
    // Test 5: doomed marker (ranged miss tutti 1)
    {
      const { prev, curr } = withResolution(base, makeLR({
        isRanged: true, attackerDice: [1, 1], attackerVariable: 2, attackerTotal: 4,
        hit: false, rawDamage: 0, effectiveDamage: 0,
      }), PA_RANGED_ARCO);
      const line = narrate({ prev, curr, event: { type: 'RESOLVE_COMBAT' } });
      expect(line!.markers).toContain('doomed');
    }
  });

  it('A1: ZoC narrato solo se difensore vince l\'asta (moveInProgress=undefined post-bid)', () => {
    const prev = setup();
    const prevWithMip: any = {
      ...prev,
      phase: 'awaiting-defender-bid',
      moveInProgress: { unitId: 'A', defenderId: 'B', path: [], currentIdx: 0, attackerBid: 1 },
    };
    const currAtkLoses: any = { ...prevWithMip, moveInProgress: undefined, phase: 'choosing-action' };
    const line = narrate({ prev: prevWithMip, curr: currAtkLoses, event: { type: 'BID_MOVEMENT', amount: 2 } });
    expect(line).not.toBeNull();
    expect(line!.text).toMatch(/zona|controlla|tiene la linea/);
    // eslint-disable-next-line no-console
    console.log(`  [zoc-blocked] ${line!.text}`);

    // Caso atk vince: moveInProgress ancora definito → silenzio (no narrazione)
    const currAtkWins: any = { ...prevWithMip, phase: 'choosing-action' };
    const lineWin = narrate({ prev: prevWithMip, curr: currAtkWins, event: { type: 'BID_MOVEMENT', amount: 0 } });
    expect(lineWin).toBeNull();
  });

  // ===========================================================================
  // Dump cronaca completa: arciere vs tank — verifica tono "vivo"
  // ===========================================================================
  it('CRONACA — dump partita completa arciere vs tank', async () => {
    const { runBattle } = await import('../../scripts/simulate');
    const r = runBattle('arciere', 'tank', 9001, 30, true, 19, {
      modeA: 'hard',
      modeB: 'heuristic',
    });
    // rawLog contiene tutto, ma noi vogliamo solo gli eventi narrabili.
    // Replay manuale per generare la cronaca completa.
    let s = createInitialState({
      units: [
        Object.assign(unitFromPreset(getPreset('arciere')!, 'A', { q: 8, r: 0 }, 'Arciere'), { id: 'A' }),
        Object.assign(unitFromPreset(getPreset('tank')!, 'B', { q: 16, r: 0 }, 'Tank'), { id: 'B' }),
      ],
      board: { cols: 24, rows: 18 },
      rngSeed: 9001,
    });
    // Mini-driver: replica i dispatch da runBattle ma chiama narrate ad ogni evento
    const events: { ev: any; text: string | null }[] = [];
    void r;
    // Per semplicità, simulo eventi base usando le AI direttamente
    const { aiDecideStudentMlp } = await import('../../src/ai/studentMlpAi');
    const { aiDecideAction, aiDecideSlancio, aiDecideAttackerDice, aiDecideDefense } = await import('../../src/ai/basicAi');
    let safety = 600;
    s = (() => { const prev = s; const curr = reduce(s, { type: 'START_ROUND' }); events.push({ ev: { type: 'START_ROUND' }, text: narrate({ prev, curr, event: { type: 'START_ROUND' } })?.text ?? null }); return curr; })();
    while (s.phase !== 'game-over' && safety-- > 0) {
      const activeId = s.turnOrder[s.currentTurnIdx];
      if (!activeId) break;
      const u = s.units[activeId];
      if (!u) break;
      let ev: any;
      if (s.phase === 'turn-start') {
        ev = u.faction === 'A' ? aiDecideStudentMlp(s, activeId) : { type: 'START_TURN', slancioDice: aiDecideSlancio(s, activeId) };
        if (ev.type !== 'START_TURN') ev = { type: 'START_TURN', slancioDice: 2 };
      } else if (s.phase === 'choosing-action') {
        ev = u.faction === 'A' ? aiDecideStudentMlp(s, activeId) : aiDecideAction(s, activeId);
      } else if (s.phase === 'declaring-attack') {
        ev = { type: 'CHOOSE_ATTACKER_DICE', diceN: aiDecideAttackerDice(s, activeId) };
      } else if (s.phase === 'awaiting-defense') {
        const defId = s.pendingAction!.targetId;
        const def = aiDecideDefense(s, defId);
        ev = { type: 'CHOOSE_DEFENSE', defenseType: def.defenseType, parryWith: def.parryWith, diceN: def.diceN };
      } else if (s.phase === 'resolving') {
        ev = { type: 'RESOLVE_COMBAT' };
      } else if (s.phase === 'awaiting-attacker-bid' || s.phase === 'awaiting-defender-bid') {
        ev = { type: 'BID_MOVEMENT', amount: 0 };
      } else if (s.phase === 'awaiting-carica') {
        ev = { type: 'CHOOSE_CARICA', amount: 0 };
      } else {
        break;
      }
      const prev = s;
      const prevPos = ev.type === 'MOVE' ? s.units[ev.unitId]?.position : undefined;
      s = reduce(s, ev as GameEvent);
      // MOVE rifiutato → END_TURN fallback
      if (ev.type === 'MOVE' && prevPos) {
        const after = s.units[ev.unitId];
        if (after && after.position.q === prevPos.q && after.position.r === prevPos.r && s.phase === 'choosing-action') {
          s = reduce(s, { type: 'END_TURN' });
          continue;
        }
      }
      const line = narrate({ prev, curr: s, event: ev });
      events.push({ ev, text: line?.text ?? null });
    }
    // eslint-disable-next-line no-console
    console.log('\n========== CRONACA ==========');
    for (const e of events) {
      if (e.text) {
        // eslint-disable-next-line no-console
        console.log(`  · ${e.text}`);
      }
    }
    // eslint-disable-next-line no-console
    console.log(`============================== (${events.filter((x) => x.text).length} righe, ${events.length} eventi totali, vincitore ${s.winner})`);
    expect(events.filter((x) => x.text).length).toBeGreaterThan(2);
  }, 30000);
});
