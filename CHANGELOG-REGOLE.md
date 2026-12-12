# Log delle modifiche alle regole

Ogni modifica al motore delle regole (`src/core`), alle AI o ai testi delle regole, con decisione, file e verifica.
Le decisioni complete stanno in `DECISIONS.md`; l'audit che le ha originate in
`../hex-tactics-3d/docs/2026-12-12_audit-regole-core.md`.

## 2026-12-12 — Correzioni dall'audit «core vs regole scritte» (ramo `regole/audit-2026-12`, unito in `feat/skirmish` e pubblicato)

Decise da Valerio il 12/12/2026 (tutte le proposte, con varianti su A8, A11, A12).

| ID | Decisione | Cosa cambia | File |
|---|---|---|---|
| A1 | D-061 | Zona di controllo misurata basetta-basetta (prima centro-centro: con portata 1-2 l'asta non scattava mai) | `core/reducer.ts` `checkThreatZone`; BattleScene evidenzia la zona per ogni arma con reach ≥ 1 |
| A2 | D-062 | Con slancio < 1 niente asta: il movimento si ferma senza spese (prima: slancio −1) | `core/reducer.ts` `advanceMovement` |
| A3 | D-063 | Tetto dell'impeto prima del trasferimento anche nel percorso AI (prima l'AI trasferiva da impeto non limitato) | `core/turn.ts` `applyTurnStartImpl` |
| A4 | D-064 | Dadi d'attacco ridotti al tetto; difesa 1..tetto; con tetto 0 la difesa diventa «nessuna» (prima: parata con 0 dadi) | `core/reducer.ts` `attackDiceCap`, `defenseDiceCap` |
| A5 | D-064 | `DECLARE_ATTACK` rifiutato per alleato, arma non impugnata, modo inesistente, fuori portata, tiro a distanza impossibile | `core/reducer.ts` `doDeclareAttack` |
| A6 | D-064 | Armi a 2 mani: fino a 3 dadi PG in attacco (modo a 2 mani) e in parata (arma con un modo a 2 mani) | `core/reducer.ts`; BattleScene usa i tetti del reducer |
| A7 | D-065 | `basicAi` e `utilityAi` non leggono più i dadi d'attacco privati (stima `min(2, dadi azione)`) | `ai/basicAi.ts`, `ai/utilityAi.ts` |
| A8 | D-066 | Colpo di scudo: `attackFixedBonus` (non la parata), somma la carica, ammesso in posizione difensiva e ne fa uscire (prima: eccezione). Dalla difensiva si esce solo così, parando o di proposito (confermato) | `core/combat.ts` `composeShieldAttackRoll`, `core/reducer.ts`; BattleScene |
| A9 | D-068 | Tiro di slancio: il residuo negativo dell'impedimento toglie slancio (sotto 0: impeto), anche nel round 0 | `core/turn.ts` |
| A10 | D-069 | Documentato: primo turno senza recupero dadi (già nel codice) | `DECISIONS.md`, `CLAUDE.md` |
| A11 | D-067 | Posizione difensiva: in mischia lo scudo (parata × 2) riduce il DANNO; parare dalla posizione la fa cadere | `core/combat.ts` `applyDamageWithArmor`, `core/reducer.ts`; BattleScene |
| A12 | D-068 | Con 0 dadi di slancio lo slancio vale 2 (l'agilità; prima 0) | `core/turn.ts` |
| A13 | D-070 | Vittoria subito, appena una fazione è a terra (prima: a fine round) | `core/reducer.ts` `doResolveCombat` |
| A14 | D-071 | AI base: modo d'attacco col valore atteso più alto (Spadaccino: 2 mani +6, non 1 mano +2) | `ai/basicAi.ts` `bestAttackModeIdx` |
| B1-B10 | D-072 | Documenti allineati al codice: impedimento sulla variabile, asta D-052, trasferimento D-056, arco corto N=4, lancia 3m +4, balestra D-057, nessuna gittata massima, carica per tutti, schivata in parità = schivato, esagono di tiro automatico | `CLAUDE.md`, `DECISIONS.md` (D-012, D-017, D-039 superate), `data/manual.ts`, testi asta di BattleScene |

Altro nello stesso ramo:
- **BattleScene**: la scelta dei dadi d'attacco reggeva solo armi (`getWeapon(id)!`): col colpo di scudo si rompeva. Ora gestisce lo scudo. Dadi di slancio limitati ai dadi disponibili dopo il recupero, come fa il reducer.
- **`scripts/simulate.ts`**: il driver AI contro AI non gestiva carica e aste e chiudeva la partita come «timeout» (17-21 partite su 49 già con le regole vecchie); ora le gestisce.
- **Test**: nuovi `tests/core/regole_2026_12.test.ts` (15 test, uno o più per decisione; falliscono tutti sulle regole vecchie, ciascuno per la regola che prova). Aggiornati: `phase1.test.ts` (usava armi inesistenti `lancia_2m_1h`, `lancia_3m_2h`), `combatNarrator.test.ts` (tirava con l'arco scarico, ora rifiutato), `skirmish_mirror_sanity.test.ts` (N da 20 a 100: con 20 partite il 4v4 usciva al 75% per caso). Nuovo `tests/sim/ai_vs_heuristic_matrix.test.ts` (solo a richiesta, `EVAL_N`).

### Verifiche
- Vitest: 278 passati, 24 saltati (prima: 263 / 23). Playwright e2e del gioco Phaser: 32/32.
- Mirror euristica, 200 partite, vecchie → nuove regole: 4v4 56% → 51%, 3v3 53% → 58,5%, 2v2 spadaccini 62% → 53% (tutto entro il rumore, ±7).
- AI addestrate contro l'euristica (matrice 7×7 preset, 20 partite ciascuna = 980 per modalità, margine ±3), vecchie → nuove regole:
  - `hard` (studentMlp) 48,8% → 42,9%
  - `hard-lite` 37,5% → 32,1%
  - `skirmish` 81,3% → 76,0%

  Tutte perdono 5-6 punti. **Decisione (D-073): niente riaddestramento**; per il gioco web bastano AI deterministiche. L'euristica di riferimento però è cambiata anch'essa (A14 la rafforza, A7 le toglie l'informazione privata) e le reti non hanno mai visto aste frequenti (A1). Da valutare il riaddestramento. I modelli NvN 5b/5c non sono misurati qui.
