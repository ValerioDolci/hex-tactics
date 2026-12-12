/**
 * Correzioni regole del 12/12/2026 (audit core vs regole scritte, decisioni di Valerio).
 * Un blocco per decisione: D-061 … D-071 (vedi DECISIONS.md e CHANGELOG-REGOLE.md).
 * Gli stati si costruiscono a mano (come phase1.test.ts) per provare il singolo handler.
 */
import { describe, it, expect } from 'vitest';
import { GameState } from '@core/state';
import { reduce } from '@core/reducer';
import { createBaselineUnit, Unit } from '@entities/Unit';
import { offsetToAxial } from '@core/hex/coords';
import { applyDamageWithArmor, composeShieldAttackRoll, BASE_PG_FIXED } from '@core/combat';
import { applyTurnStart } from '@core/turn';
import { getImpedimentTotal } from '@core/stats';
import { createRng } from '@utils/rng';
import { aiDecideAction, aiDecideDefense, bestAttackModeIdx } from '@ai/basicAi';
import { getWeapon } from '@data/weapons';

function makeUnit(o: {
  id: string;
  faction: 'A' | 'B';
  col: number;
  row?: number;
  weapon?: string;
  offhand?: string;
  armor?: string;
  slancio?: number;
  dadi?: number;
}): Unit {
  const u = createBaselineUnit({ id: o.id, name: o.id, faction: o.faction, position: offsetToAxial({ col: o.col, row: o.row ?? 9 }) });
  u.weapon = o.weapon;
  u.offhand = o.offhand;
  u.armor = o.armor;
  if (o.slancio != null) u.slancio = o.slancio;
  if (o.dadi != null) u.dadiAzione = o.dadi;
  u.positionAtTurnStart = u.position;
  u.actionTakenThisTurn = false;
  return u;
}

function makeState(units: Unit[], phase: GameState['phase'], extras: Partial<GameState> = {}): GameState {
  const map: Record<string, Unit> = {};
  for (const u of units) map[u.id] = u;
  return { round: 1, turnOrder: units.map((u) => u.id), currentTurnIdx: 0, units: map, board: { cols: 24, rows: 18 }, phase, log: [], rngSeed: 42, ...extras };
}

const rejected = (s: GameState) => s.log.length > 0 && s.log[s.log.length - 1]!.message.startsWith('[reducer] evento');
const declare = (weaponId: string, attackModeIdx = 0, isRanged = false) =>
  ({ type: 'DECLARE_ATTACK', attackerId: 'A', targetId: 'B', weaponId, attackModeIdx, isRanged }) as const;

describe('D-061 (A1) — zona di controllo misurata basetta-basetta', () => {
  it('con una spada (portata 1) l’asta scatta quando le basette arrivano a contatto', () => {
    const a = makeUnit({ id: 'A', faction: 'A', col: 2, weapon: 'spada', slancio: 8 });
    const b = makeUnit({ id: 'B', faction: 'B', col: 10, weapon: 'spada', slancio: 5 });
    const s = reduce(makeState([a, b], 'choosing-action'), { type: 'MOVE', unitId: 'A', targetHex: offsetToAxial({ col: 7, row: 9 }) });
    expect(s.phase).toBe('awaiting-attacker-bid');
    expect(s.moveInProgress?.defenderId).toBe('B');
  });
});

describe('D-062 (A2) — niente asta con slancio < 1', () => {
  it('il movimento si ferma davanti alla zona senza spese e lo slancio non va sotto 0', () => {
    const a = makeUnit({ id: 'A', faction: 'A', col: 6, weapon: 'spada', slancio: 0 });
    const b = makeUnit({ id: 'B', faction: 'B', col: 10, weapon: 'spada', slancio: 5 });
    const start = a.position;
    const s = reduce(makeState([a, b], 'choosing-action'), { type: 'MOVE', unitId: 'A', targetHex: offsetToAxial({ col: 7, row: 9 }) });
    expect(s.phase).toBe('choosing-action');
    expect(s.moveInProgress).toBeUndefined();
    expect(s.units.A!.position).toEqual(start);
    expect(s.units.A!.slancio).toBe(0);
  });
});

describe('D-063 (A3) — trasferimento impeto→slancio uguale per AI e giocatore', () => {
  it('percorso atomico (AI) e percorso in due passi (umano) danno gli stessi numeri sopra il tetto', () => {
    const a = makeUnit({ id: 'A', faction: 'A', col: 2, weapon: 'spada' });
    a.impeto = 400; // ben sopra il tetto hp + impeto iniziale
    a.turnsPlayed = 3;
    const b = makeUnit({ id: 'B', faction: 'B', col: 20, weapon: 'spada' });
    const base = makeState([a, b], 'turn-start');
    const atomic = reduce(base, { type: 'START_TURN', slancioDice: 1, impetoToSlancio: 5 });
    let twoStep = reduce(base, { type: 'START_TURN', slancioDice: 1, deferTransfer: true });
    if (twoStep.phase === 'awaiting-impeto-transfer') twoStep = reduce(twoStep, { type: 'IMPETO_TRANSFER', amount: 5 });
    expect(atomic.units.A!.impeto).toBe(twoStep.units.A!.impeto);
    expect(atomic.units.A!.slancio).toBe(twoStep.units.A!.slancio);
  });
});

describe('D-064 (A4, A5, A6) — limiti dei dadi e validità dell’attacco nel motore', () => {
  const duel = (aOpts: Partial<Parameters<typeof makeUnit>[0]> = {}, bOpts: Partial<Parameters<typeof makeUnit>[0]> = {}) =>
    makeState(
      [makeUnit({ id: 'A', faction: 'A', col: 6, weapon: 'spada_lunga', dadi: 6, ...aOpts }), makeUnit({ id: 'B', faction: 'B', col: 9, weapon: 'spada', dadi: 6, ...bOpts })],
      'choosing-action',
    );

  it('dadi d’attacco ridotti al tetto: 2 a una mano, 3 a due mani (manuale cap. 6)', () => {
    let s = reduce(duel(), declare('spada_lunga', 0));
    s = reduce(s, { type: 'CHOOSE_ATTACKER_DICE', diceN: 5 });
    expect(s.pendingAction?.attackerDice).toBe(2);
    let t = reduce(duel(), declare('spada_lunga', 1));
    t = reduce(t, { type: 'CHOOSE_ATTACKER_DICE', diceN: 5 });
    expect(t.pendingAction?.attackerDice).toBe(3);
  });

  it('senza dadi azione niente difesa attiva; parata con arma a due mani fino a 3 dadi', () => {
    let s = reduce(duel({}, { dadi: 0 }), declare('spada_lunga', 1));
    s = reduce(s, { type: 'CHOOSE_ATTACKER_DICE', diceN: 2 });
    s = reduce(s, { type: 'CHOOSE_DEFENSE', defenseType: 'parry', parryWith: 'weapon', diceN: 2 });
    expect(s.pendingAction?.defense).toEqual({ type: 'none', diceN: 0, parryWith: undefined });
    let t = reduce(duel({ weapon: 'spada' }, { weapon: 'spada_lunga' }), declare('spada'));
    t = reduce(t, { type: 'CHOOSE_ATTACKER_DICE', diceN: 2 });
    t = reduce(t, { type: 'CHOOSE_DEFENSE', defenseType: 'parry', parryWith: 'weapon', diceN: 9 });
    expect(t.pendingAction?.defense?.diceN).toBe(3);
  });

  it('rifiuta: bersaglio alleato, arma non impugnata, fuori portata, arco scarico', () => {
    const ally = makeState([makeUnit({ id: 'A', faction: 'A', col: 6, weapon: 'spada' }), makeUnit({ id: 'B', faction: 'A', col: 9, weapon: 'spada' })], 'choosing-action');
    expect(rejected(reduce(ally, declare('spada')))).toBe(true);
    expect(rejected(reduce(duel(), declare('ascia_2h')))).toBe(true);
    expect(rejected(reduce(duel({ col: 2 }), declare('spada_lunga')))).toBe(true);
    const bow = duel({ weapon: 'arco_lungo', col: 2 });
    bow.units.A!.weaponLoaded = false;
    expect(rejected(reduce(bow, declare('arco_lungo', 0, true)))).toBe(true);
  });
});

describe('D-065 (A7) — l’AI che difende non legge i dadi d’attacco', () => {
  it('la difesa scelta non cambia con i dadi (privati) dell’attaccante', () => {
    const s = makeState(
      [makeUnit({ id: 'A', faction: 'A', col: 6, weapon: 'spada_lunga', dadi: 6 }), makeUnit({ id: 'B', faction: 'B', col: 9, weapon: 'spada', offhand: 'scudo_medio', dadi: 6 })],
      'awaiting-defense',
      { pendingAction: { attackerId: 'A', targetId: 'B', weaponId: 'spada_lunga', attackModeIdx: 1, isRanged: false, attackerDice: 1 } },
    );
    const withThree = { ...s, pendingAction: { ...s.pendingAction!, attackerDice: 3 } };
    expect(aiDecideDefense(s, 'B')).toEqual(aiDecideDefense(withThree, 'B'));
  });
});

describe('D-066 (A8) — colpo di scudo', () => {
  it('usa il valore d’attacco dello scudo (+8 pesante, non +12 di parata) e somma la carica', () => {
    const a = makeUnit({ id: 'A', faction: 'A', col: 6, weapon: 'spada', offhand: 'scudo_pesante' });
    const roll = composeShieldAttackRoll(a, 'scudo_pesante', 1, createRng(1), { caricaAmount: 3 })!;
    expect(roll.fixed).toBe(BASE_PG_FIXED + 8 + 3);
  });

  it('in posizione difensiva si può colpire con lo scudo: si esce dalla posizione, niente errore', () => {
    const a = makeUnit({ id: 'A', faction: 'A', col: 6, weapon: 'spada', offhand: 'scudo_medio', dadi: 6 });
    a.defensiveStance = true;
    let s = reduce(makeState([a, makeUnit({ id: 'B', faction: 'B', col: 9, weapon: 'spada', dadi: 6 })], 'choosing-action'), declare('scudo_medio'));
    if (s.phase === 'awaiting-carica') s = reduce(s, { type: 'CHOOSE_CARICA', amount: 0 });
    s = reduce(s, { type: 'CHOOSE_ATTACKER_DICE', diceN: 1 });
    s = reduce(s, { type: 'CHOOSE_DEFENSE', defenseType: 'none', diceN: 0 });
    expect(() => (s = reduce(s, { type: 'RESOLVE_COMBAT' }))).not.toThrow();
    expect(rejected(s)).toBe(false);
    expect(s.units.A!.defensiveStance).toBe(false);
  });
});

describe('D-067 (A11) — posizione difensiva', () => {
  it('lo scudo in posizione riduce il danno (parata × 2), insieme all’armatura', () => {
    const t = makeUnit({ id: 'B', faction: 'B', col: 9, weapon: 'spada', offhand: 'scudo_medio', armor: 'armatura_media' });
    const normal = applyDamageWithArmor(t, 40).effectiveDamage;
    t.defensiveStance = true;
    expect(normal - applyDamageWithArmor(t, 40).effectiveDamage).toBe(16); // scudo medio: parata +8 × 2
  });

  it('parare dalla posizione difensiva la fa cadere', () => {
    const b = makeUnit({ id: 'B', faction: 'B', col: 9, weapon: 'spada', offhand: 'scudo_medio', dadi: 6 });
    b.defensiveStance = true;
    let s = reduce(makeState([makeUnit({ id: 'A', faction: 'A', col: 6, weapon: 'spada', dadi: 6 }), b], 'choosing-action'), declare('spada'));
    s = reduce(s, { type: 'CHOOSE_ATTACKER_DICE', diceN: 1 });
    s = reduce(s, { type: 'CHOOSE_DEFENSE', defenseType: 'parry', parryWith: 'offhand', diceN: 1 });
    s = reduce(s, { type: 'RESOLVE_COMBAT' });
    expect(s.units.B!.defensiveStance).toBe(false);
  });
});

describe('D-068 (A9, A12) — tiro di slancio', () => {
  it('con 0 dadi lo slancio vale 2 (l’agilità)', () => {
    const u = makeUnit({ id: 'A', faction: 'A', col: 6, weapon: 'spada' });
    u.turnsPlayed = 2;
    expect(applyTurnStart(u, 0, createRng(3)).slancio).toBe(BASE_PG_FIXED);
  });

  it('il residuo negativo dell’impedimento toglie slancio (e oltre lo 0 impeto)', () => {
    const u = makeUnit({ id: 'A', faction: 'A', col: 6, weapon: 'ascia_2h', offhand: undefined, armor: 'armatura_pesante' });
    u.turnsPlayed = 2;
    u.slancio = 0;
    const imp = getImpedimentTotal(u);
    expect(imp).toBeGreaterThan(10); // un dado non basta a coprire l'impedimento
    const after = applyTurnStart(u, 1, createRng(5));
    expect(after.slancio).toBe(0);
    expect(after.impeto).toBeLessThan(u.impeto);
  });
});

describe('D-070 (A13) — vittoria immediata', () => {
  it('l’ultimo nemico a terra chiude la partita subito, senza aspettare la fine del round', () => {
    const b = makeUnit({ id: 'B', faction: 'B', col: 9, weapon: 'spada', dadi: 6 });
    b.hp = 1;
    let s = reduce(makeState([makeUnit({ id: 'A', faction: 'A', col: 6, weapon: 'spada_lunga', dadi: 6 }), b], 'choosing-action'), declare('spada_lunga', 1));
    s = reduce(s, { type: 'CHOOSE_ATTACKER_DICE', diceN: 3 });
    s = reduce(s, { type: 'CHOOSE_DEFENSE', defenseType: 'none', diceN: 0 });
    s = reduce(s, { type: 'RESOLVE_COMBAT' });
    expect(s.units.B!.alive).toBe(false);
    expect(s.phase).toBe('game-over');
    expect(s.winner).toBe('A');
  });
});

describe('D-071 (A14) — l’AI base sceglie il modo d’attacco migliore', () => {
  it('spada lunga: 2 mani (+6) invece di 1 mano (+2)', () => {
    expect(bestAttackModeIdx(getWeapon('spada_lunga')!)).toBe(1);
    const s = makeState([makeUnit({ id: 'A', faction: 'A', col: 6, weapon: 'spada_lunga', dadi: 6 }), makeUnit({ id: 'B', faction: 'B', col: 9, weapon: 'spada' })], 'choosing-action');
    const ev = aiDecideAction(s, 'A');
    expect(ev.type).toBe('DECLARE_ATTACK');
    if (ev.type === 'DECLARE_ATTACK') expect(ev.attackModeIdx).toBe(1);
  });
});
