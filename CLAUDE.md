# hex-tactics — Tactical RPG a turni con esagoni

> **Nome cartella provvisorio**. Da rinominare quando Valerio sceglie un titolo definitivo.

---

## 🔄 Rollback marker

Per **rollback rapido al pre-skirmish** in caso di problemi futuri:

```bash
git checkout design/codex-tacticus       # @ 6189209, base stabile pre-skirmish
PATH=/opt/homebrew/bin:$PATH SINGLEFILE=1 /opt/homebrew/bin/node node_modules/.bin/vite build
bash scripts/deploy_pages.sh "rollback to pre-skirmish baseline"
```

| Branch | Commit | Descrizione |
|---|---|---|
| `main` | `a8d05e6` | legacy pre-codex |
| `design/codex-tacticus` | `6189209` | base stabile pre-skirmish, 1v1 OK |
| `feat/skirmish` (live) | ramo + `regole/audit-2026-12` | dal 12/12/2026: regole corrette D-061…D-073 (vedi CHANGELOG-REGOLE.md) |
| `feat/skirmish` pre-regole | `b838922` | ultimo commit con le regole precedenti al 12/12/2026 |

**Rollback alle regole precedenti al 12/12/2026**: `git checkout b838922`, poi build SINGLEFILE e deploy come sopra.

**Cherry-pick consigliato se vuoi solo i bug fix AI senza skirmish**:
```bash
git checkout design/codex-tacticus
git cherry-pick 67b23a2 fbf1464 34b61bd 7001540 440904c
# bounds + A+B+E + F + propagation + refactor cleanup
```

---

## 🆕 Esperimenti V4/V5/V6 — generalizzazione su build custom (2026-05-16/17)

### TL;DR — esito sessione

❌ **Non riusciti a battere Stage 5b/5c live in modo significativo**. 5b/5c restano i modelli AI in produzione (`★ Maestro Generalista` e `★★ Maestro Esteso`).

✅ **Diagnostica solida**: il problema NON è il modello, è che Stage 5b è già al **soft-cap** vs basic_ai (95-97% su 1v1-4v4) e i 7 preset standard hanno troppa poca varianza nelle feature outcome per offrire margini di miglioramento misurabili.

### Esperimenti tentati (in ordine)

| Esperimento | Approccio | Risultato | File |
|---|---|---|---|
| **V4 from-scratch** | obs outcome-based 114 feat, cold start | ❌ Plateau 5-15% WR (evasion policy) | `obs_features_v4.py` |
| **V4 + imitation** | clono basic_ai poi MAPPO | ✅ Sblocca cold-start (1v1: 27→98% WR) | `imitation_v4.py` |
| **V4 curriculum 1v1→NvN** | preset-incrementale | ⚠️ Vince 1v1 (90%) ma crolla NvN | `curriculum_v4*.sh` |
| **V5 ibrido** (V3+V4 derivati) | warm extension da 5b (espando primo layer 118→158) | ✅ ≈ 5b sui standard, leggero edge custom | `obs_features_v5.py`, `expand_5b_to_v5.py` |
| **V5 v2 (147 build random)** | fine-tune V5 con varietà alta | ❌ Catastrophic forgetting (-20pt) | — |
| **V5 B (80/20 mix)** | warm v5_v1 + 80% std + 20% custom | ⚖️ Equivalente std, +edge su 2 custom matchup (n=100 verified) | — |
| **V5 C (60/40 curato)** | warm v5_v1 + 28 build curate | ❌ Regressione overall | — |
| **V6 (capacity bump)** | hidden 256 × 4, 10M step, pool 1228 teams | ❌❌ FALLIMENTO totale (50-66% standard vs 95% v5_v1) | — |

### Numeri solidi (eval n=100, CI 95%)

```
Format  5b live  v5_v1   V5 B    V6 (10M)
1v1     97±3     95±4    95±4    66±9   ← V6 disastro
2v2     91±6     96±4    95±4    58±10
3v3     86±7     96±4    89±6    53±10
4v4     87±7     86±7    89±6    50±10
```

**5b/v5_v1/B statisticamente equivalenti** sui standard. V6 con scaling brute-force ha PEGGIORATO tutto.

### Pattern interessanti su build custom (n=60)

| Matchup | v5_v1 | V5 B | V6 |
|---|---|---|---|
| spa_b4000 vs spa | 55±13 | **87±9** | 13±9 |
| arc_b6000 vs tank | 77±11 | 78±10 | 47±13 |
| 3v3 mix high vs std | 88±8 | **95±6** | 85±9 |

→ V5 B mostra edge VERO su 2 matchup custom (fuori CI). V6 disastro generale.

### Lessons learned

1. **5b è al soft-cap**: vs basic_ai non c'è margine sopra 95-97%
2. **V4 features outcome sono ignorate dal modello** (feature importance: G2 self 2.3%, G5 enemy 1.2%) — varianza ridotta nei 7 preset standard
3. **Aggiungere varietà custom in training = catastrophic forgetting** (V5 v2/C/V6 lo confermano)
4. **Imitation learning funziona** per warm-start ma clona policy mediocre del basic_ai
5. **Scaling brute-force (capacity + step + varietà)** NON aiuta da solo

### Cosa servirebbe veramente per generalizzazione vera

Per battere 5b in modo statisticamente significativo serve approccio radicale (10-15h compute + dev):
- **Self-play snapshot rotation** (no solo basic_ai opponent)
- **Multi-task learning** con loss separati per build type
- **Architettura specializzata** (attention layer su features outcome)
- **Game design change**: skill tier che veramente cambino gameplay (non solo +N tiro)
- **Reward shaping fine**: damage/turno, kill bonus, no solo win/loss
- **Pool training generato algoritmicamente** durante training (no preset fissi)

### Modelli salvati (nightly_results/)

- `skirmish_v5_v1_best.zip` — V5 ibrido, 158 feat, ≈ 5b sui standard
- `skirmish_v5_distilled.pt` — MLP 36K params
- `skirmish_v5_b_mix80_20.zip` — B, edge custom verified
- `skirmish_5b_expanded_v5.zip` — 5b weights estesi a 158 dim (warm base)
- `skirmish_v6_failed_capacity_bump.zip` — V6 fallito (riferimento)
- `imitation_v6_h256.zip` — imitation hidden 256 (warm pre-V6)
- `v5_extra_builds.json` — 147 build auto-generate (7 archetipi × 7 budget × 3 variants)

### Codice esperimenti (committato)

- `python/hex_tactics/ai/obs_features_v4.py` — 114 feat outcome-based (riferimento)
- `python/hex_tactics/ai/obs_features_v5.py` — 158 feat ibride V3+V4 derivati
- `python/cfr/imitation_v4.py` — behavior cloning da basic_ai
- `python/cfr/expand_5b_to_v5.py` — warm extension primo layer (V3 118 → V5 158)
- `python/balance_tools/build_generator.py` — genera build sensate per archetipo
- `python/balance_tools/calibration.py` — pipeline calibrazione costo base PG (best 500-1000)
- `python/cfr/skirmish_mappo.py` — CLI: `--preset-pool-json`, `--reward-shape-coef`
- `python/hex_tactics/data/presets.py` — load extra builds da JSON via env var

**PRODUZIONE INTOCCATA**: hex-tactics-play continua con Stage 5b/5c live (livelli `★ Maestro Generalista` e `★★ Maestro Esteso`). Nessuna modifica TS in questa sessione.

---

## 🆕 AI Stage 5b "Maestro Generalista" + bug audit (2026-05-15/16)

### Cosa è live (sessione 2026-05-15/16)

**AI Master Stage 5b** — nuovo livello `★ Maestro Generalista` nel MainMenu:
- Trained MAPPO 3M step + warm start dal Stage 3, curriculum `team_size_pool=[1,2,3,4]`
- Distillato a MLP hidden=96 (32K params, 170KB inline base64)
- **Performance vs basic_ai**: 1v1=92% / 2v2=96% / 3v3=90% / 4v4=80% → **media 89.5%**
- Vince contro Stage 3 (81%) e Stage 4 (80%) → unifica i 3 modelli con un singolo
- File consumer: `src/ai/studentMlpAiSkirmishMaster.ts`, weights `studentMlpWeightsSkirmishMaster.ts`

**Bug fix in `basicai_opponent_via_state`** (`hex_tactics_env/skirmish_env.py`):
- Fallback restituiva sempre prima `EventMove` legale → mossa identità → loop infinito in `_advance_to_self_turn` per matchup con team grandi + mix preset (specialmente ranged)
- Fix: `rng.choice(candidates)` invece di `return i` su prima trovata
- Riduzione bug: 58 → 6 sospetti (-90%) su 223 matchup balance test

### Balance test overnight 2026-05-16

Eval Stage 5b distilled su 223 matchup a parità di budget exp. Sistema costo: PG base = 1000 exp + skill_cost. Tier ladder lite/med/high/elite (1000/3000/5000/7000).

**Pattern emersi (ora misurati con dati puliti)**:
1. **Lite_stack ingiocabile** (93% tie su 5+ unit lite): sistema "costo base 1000 + 0 skill" da rivedere — lite andrebbe alzato a ~1500 con armatura leggera + 1 skill
2. **Tier ranking**: lite ≪ med ≈ high < elite (gap 2-25%)
3. **Quality > Quantity**: 2 high mix vs 3 med mix = 90% (qualità batte)
4. **1 elite vs 4 lite ranged** = 50% (perfectly balanced — interessante per design)
5. **1 tank_elite vs 4 spa_lite** = 7% (swarm batte tank elite)
6. **Composizione conta più del tier**: 3 med diff vs 3 med = 87%

**Tool riproducibili** in `python/balance_tools/` (extra_presets monkey-patch + eval + analyze + summary).

### Decisioni game-design pending (post test)

- Rivedere "lite" da 1000 a ~1500 exp con gear minimo (armatura leggera + 1 skill)
- Decidere se sistema "costo base PG" è la strada o serve altro pricing
- Sostituire `skirmish` + `skirmish-1v1` con solo `skirmish-master` in futuro? Per ora coesistono.

---

## 🆕 Skirmish — Phase 1 chiusa + AI cleanup (2026-05-15)

### Cosa è live
- **Build-a-team con budget exp** (`SkirmishSetupScene`): 4000 exp/faction default, 7 preset selezionabili (1750-2000 exp ciascuno), min 1 / max 10 unit.
- **AI NvN-aware**: `pickTargetForAction(state, me, { positionOverride })` sceglie main threat (HP × pericolosità × prossimità), con posizione di turn-start stabile per evitare oscillazioni in skirmish 4+.
- **`teamAi.ts`** wrapper per logica team-level futura.
- **`TeamRosterHUD`**: pannello multi-unit (visibile solo se >1 unit per faction).
- **Core reducer 100% NvN-ready** senza modifiche.

### Bug AI fixati nella sessione (vedi `REVIEW_2026-05-15.md` §2.2)
| Bug | Origine | Dove |
|---|---|---|
| A — oscillazione main_threat | Phase 1.2 (mio) | `pickTargetForAction` |
| B — `reach ?? 1` per ranged-only | commit iniziale | `aiDecideSlancio`, `utilityAi` |
| E — transfer impeto→slancio mai usato | commit iniziale (omissione) | `aiDecideTurnStart` (nuovo) |
| F — `count++` invece di `skill.level` | commit iniziale | `countImpReductionsForEquip` |
| G — `findBestMoveToward` no bounds | commit iniziale | unità andavano a r=-90 |

**Refactor pulizia successivo**:
- `countImpReductionsForEquip` rimosso, sostituito da `getImpedimentTotal` ufficiale (`core/stats.ts`)
- `pickTargetForAction(positionOverride?)` sostituisce trick `{ ...unit, position: ... }` ripetuto in 4 file
- Test CI sanity mirror: `tests/sim/skirmish_mirror_sanity.test.ts` cattura regressioni AI in CI

### Limiti noti → Phase 2
- **10v10 stallo finale** (~200 round, 4 alive su 20): mappa 24×14 troppo stretta. Phase 2.1: mappa scalabile.
- **ActionMenu no scroll**: con 5+ nemici × attack modes voci escono viewport. Phase 2.2.
- **Mirror 2v2 spa+spa 60-80/40-20**: alpha strike spada lunga 2h, da indagare. Phase 2.3.
- **Arcieri OP vs solo-melee** (80-90% WR): scelta di design aperta (cap transfer, nerf reload, ecc.). Phase 2.3.

### Phase 2 (TODO)
- 2.1 Mappa scalabile per team size (es. 24+6×N cols)
- 2.2 `ActionMenu` scrollabile
- 2.3 Bilanciamento iterativo preset + scelta strategia balance arcieri
- 2.4 Investigare alpha strike spada lunga 2h

### Phase 3 (retrain Deep CFR per skirmish — design doc)

**Approccio scelto: 3.B Unit-centric con teammates-as-environment.**

Ogni unit decide indipendentemente (no comunicazione team), ma l'obs space si arricchisce di feature aggregate del proprio team e del team avversario:

- `team_self`: # unit alive, HP medio team, slancio medio, distanza media al nemico
- `team_opp`: # unit alive, HP medio team avversario, distanza media
- `pos_in_team`: rank tactico (sono il più ferito / il più sano / vicino al nemico)

**Pipeline training**:
1. Estendi `python/cfr/abstract_game.py` per stato N unit per faction
2. Riusa MLP small attuale come **base policy** (transfer learning)
3. Fine-tune con curriculum: 1v1 (1k epoch) → 2v2 (5k) → 3v3 (5k) → 4v4+
4. Distill nuovo `studentMlpWeights.ts`
5. Sostituisci `aiDecideTeamHard` col nuovo MLP team-aware

**Costo stimato**: 20-30h compute overnight Mac M4 + ~10h codice. **Da fare DOPO** Phase 2.

---

## File del progetto — leggere SEMPRE a inizio sessione

| File | Cosa contiene | Quando aggiornare |
|---|---|---|
| **`CLAUDE.md`** (questo file) | Regole di gioco, skill system, regole operative del progetto, stato corrente | Quando cambiano regole, decisioni di alto livello, stato |
| **`ARCHITECTURE.md`** | Stack, struttura cartelle, pattern (core/ vs Phaser, reducer pattern, test strategy) | Quando si cambia un pattern architetturale |
| **`DECISIONS.md`** | Log ADR delle decisioni prese, con razionale. ID `D-NNN`. | A ogni nuova decisione architetturale o di design |
| **`TODO.md`** | Piano completo M1→M13 (fine MVP), task granulari, stato avanzamento | Real-time durante il lavoro: task `[ ] → [~] → [x]` |

**Regola di sessione**: a inizio di ogni sessione su questo progetto, **leggere tutti e 4 i file** (in quest'ordine) prima di rispondere a Valerio. Niente ricostruzioni da memoria.

---

## Stato corrente

**Fase**: **Post-MVP + Skirmish Phase 1 + AI esperimenti V4/V5/V6 (sessione 2026-05-16/17)**.

**MVP**: 13 milestone M1→M13 chiuse.
**Post-MVP**: Skirmish NvN Phase 1 + Stage 5b/5c live + esperimenti V4-V6 documentati (vedi sezioni dedicate).

**Suite test**: **263 test pass + 23 skip Playwright** (su 286 totali, ~5s execution).

**AI live in produzione** (hex-tactics-play/main):
- `★ Maestro Generalista` (Stage 5b distillato, 32K params, 170KB)
- `★★ Maestro Esteso` (Stage 5c distillato, 32K params, 170KB)

**Esperimenti chiusi senza deploy nuovo** (V4/V5/V6): documentati in sezione dedicata, modelli salvati in `python/cfr/nightly_results/`.

**Ultimo commit**: `feat/skirmish` @ `24f3b19` (V4/V5 esperimenti + balance pipeline).

### Sessione 2026-05-15 pomeriggio — fix UI + narrator (working tree, non ancora committato)

5 deploy successivi su `hex-tactics-play/main`:

1. **Popup "Impeto → Slancio" mentiva** sul cap (BASE_PG_FIXED dimenticato): mostrava "max teorico 7" invece di 9 per spadaccino 1d, cap 8 invece di 6 → reducer truncava in silenzio. Vedi D-056.
2. **Refactor flusso turn-start umano** — split `START_TURN` in due fasi (`deferTransfer: true` + nuovo evento `IMPETO_TRANSFER`): ora si rolla prima e poi lo slider mostra il **cap reale** post-roll (`maxRoll − slancioRollato`). AI e back-compat invariati. Vedi D-056.
3. **UI ricarica armi** allineata al path costo-slancio: bottone visibile per archi (prima invisibile per umani, archi non ricaricabili manualmente!), niente popup-bugia per balestra. Vedi D-057.
4. **Popup attacco ranged** mostra tutti i numeri concreti dei modificatori (visibilità, distanza/N, slancio target, scudo passivo, RD armor, kite penalty). Vedi D-059.
5. **Narrator A+B+C** — bug ZoC, NvN nemico rilevante, frasi legate a residual/dadi (NARROW/WIDE, LUCKY/DOOMED, RANGED_MISS_SHORT/DEFENDED/FAR, ARMOR_HEAVY), marker situazionali (FIRST_BLOOD, HP_CRITICAL, TIE_PERFECT). Vedi D-058.

**File toccati (working tree, da committare)**:
- `src/core/events.ts`, `src/core/state.ts`, `src/core/reducer.ts`, `src/core/turn.ts`: nuovo evento + nuova fase + applyImpetoTransfer
- `src/scenes/BattleScene.ts`: askSlancio refactor, askImpetoTransferPostRoll, ricarica corretta, popup ranged completo
- `src/ui/combatNarrator.ts`: 14 nuovi pool template, capitalize post-process, bug logici fixati
- `tests/ui/combatNarrator.test.ts`, `tests/sim/slancio_rng_smoke.test.ts`: +14 nuovi test

### Branch attivo

- **`feat/skirmish`** @ `440904c` + working tree (5 fix di sessione, da committare):
  - Skirmish Phase 1 completa (build-a-team, target picker NvN, TeamRosterHUD, multi-deploy)
  - 5 bug fix AI heuristic (A oscillazione, B reach, E transfer impeto→slancio, F skill.level, G bounds check)
  - 3 propagation fix ad altri AI (utilityAi, mctsAi, studentMlp/Multi, legalMoves)
  - Refactor pulizia: `getImpedimentTotal` unificato, `pickTargetForAction(positionOverride?)`
  - Test CI sanity mirror: cattura regressioni AI in CI (WR mirror ∈ [30%, 70%])
  - **+ Sessione 2026-05-15 pomeriggio (D-056..D-059): UI/narrator fix completi**
- **`design/codex-tacticus`** @ `6189209` (base stabile pre-skirmish, rollback safe)
- **`main`** @ `a8d05e6` (legacy)

### Cosa funziona (gameplay)

- Mappa esagonale 24×14 con camera fissa + deploy zone 7-hex (1v1) o lineare verticale (skirmish NvN)
- Movimento click-to-move con highlight slancio + costo applicato + zona di controllo (asta Meccanica A)
- Combat mischia con schivata/parata attiva + info nascosta hot-seat
- Combat ranged con LoS dai 7 esagoni
- **6 AI distinte**: heuristic (Easy), utility (sperim.), q-learning (sperim.), MCTS (sperim.), MLP distillato (Hard, live), ONNX Deep CFR (Expert, solo multi-file)
- **Combat narrator overlay**: cartiglio vellum con narrazione asciutta-poetica degli eventi, posizione bottom + auto-hide popup
- **Skirmish 1v1 → 10v10**: build-a-team con budget exp (default 4000), 7 preset selezionabili, modalità Umano/AI easy/AI hard
- **TeamRosterHUD**: pannello multi-unit visibile solo in skirmish
- Persistenza setup in localStorage

### Cosa è rimandato

- Character builder UI completo (D-035, D-036) — i 7 preset coprono le build standard
- Asset sprite reali (rendering vettoriale spartano)
- Audio (BGM + SFX)
- Multiplayer online (architettura predisposta)
- Animazioni movimento avanzate

### Bilanciamento corrente

**Mirror balanced (sanity check)** — heuristic AI vs heuristic AI, 20-30 partite per matchup:
- 2v2 mirror tank+tank: 60/40
- 2v2 mirror spa+spa: 60-80/40-20 (⚠️ varianza per alpha strike spada lunga 2h)
- 3v3 mirror balanced: 50/50 ✓
- 4v4 mirror balanced: 45-70/55-30 ✓

**Asimmetrie attese**:
- Arcieri OP vs solo-melee (90% vs all-melee 4v4) — game design (reload+shoot stesso turno)
- Tank batte fragili melee (60% vs spada in spam tank)

**Decisione balance ancora aperta** (vedi `REVIEW_2026-05-15.md` §4.4): 4 strade per nerf arcieri (cap transfer impeto→slancio, alzare reload cost, ridurre damage, lasciare OP).

### Per giocare

- **Locale**: `npm install && npm run dev` → `http://localhost:5173`
- **Live**: https://valeriodolci.github.io/hex-tactics-play/

### Documenti correlati di sessione

- **`REVIEW_2026-05-15.md`** — review completa stato + postmortem AI fix (leggere a inizio sessione skirmish/balance)
- **`BALANCE_TODO.md`** — todo bilanciamento pre-skirmish (Deep CFR)
- **`DEEP_CFR_RESULTS_2026-05-06.md`** — snapshot training Python CFR (legacy, ancora valido come riferimento)

---

## Decisioni prese

### Stack tecnico

| Componente | Scelta |
|---|---|
| Engine | **Phaser 3** |
| Linguaggio | **TypeScript** |
| Build / dev server | **Vite** |
| Runtime | Browser locale (`npm run dev` → `localhost`) |
| Asset grafici | Pack **CC0** (Kenney.nl o OpenGameArt), pixel art esagonale |
| Persistenza | `localStorage` (per character builder, save) — da confermare |
| Multiplayer | **Fuori scope MVP** — architettura predisposta per futuro server Node + Socket.io |

**Razionale stack**: Valerio vuole arrivare a multiplayer online. Pygame sarebbe stato leggermente più veloce nelle prime ore ma avrebbe forzato una riscrittura totale al passaggio multiplayer. Phaser locale single-player → aggiungere server poi è puramente additivo: client già pronto.

### Design — meccaniche

**Setting**: fantasy.

**Mappa**: griglia **esagonale**. Zone di deployment a "rosa" da **7 esagoni** (1 centrale + 6 corona).

**Sistema azioni**: ogni unità ha un **pool di dadi azione** per turno. Ogni azione (movimento, attacco, abilità) consuma dadi.

**Difese attive**: parate e schivate sono **azioni reattive** che consumano dadi azione del difensore. Crea dilemma economico costante: spendere dadi per attaccare adesso vs riservarli per sopravvivere al turno avversario.

**Iniziativa dinamica**: ricalcolata **ogni round**. Dipende da:
- Tiro del giocatore (formula da fornire)
- Danni ricevuti nel round precedente (formula da fornire)

**Progressione personaggi**: **niente classi**. Skill tree ad acquisto: il giocatore spende punti per comprare abilità + modificatori passivi. Character builder pre-battaglia.

**Bilanciamento**: tuning **rimandato a post-MVP**. Per ora si accetta che le meccaniche siano grezze, l'obiettivo è la dimostrazione del sistema.

### Scope MVP

| Aspetto | Scelta MVP |
|---|---|
| Formato battaglia | **1v1** (un eroe per parte) |
| Character builder | **Completo**: skill tree + acquisto abilità + modificatori |
| Avversario | **AI heuristic** + **hot-seat** (entrambi) |
| Mappe | 1 mappa di test |
| Multiplayer | ❌ |
| Online / account | ❌ |
| Audio | ❌ (rimandato) |
| Storia / campagna | ❌ (rimandato) |

---

## Regole di gioco (fornite da Valerio)

> Fonti autoritative: `Regole_base.docx` e `TAB_armi.docx` in `/Users/flaviacasini/claude-bot/sandboxes/valerio/`. In caso di divergenza tra questo recap e i docx, vincono i docx — questo file è una sintesi operativa.

### Personaggio (baseline)

- Fazione
- HP: **20**
- Forza / Agilità / Volontà: **2 / 2 / 2** (baseline)
- Impeto: **14** baseline teorico, ma in setup → MAX teorico tiro slancio (D-045, vedi sotto)
- Slancio: **0** baseline; al setup → roll iniziale dei dadi slancio max (vedi `apply_initial_slancio`)
- Dadi azione: pool iniziale **6**
- Equipaggiamento

**D-045 (impeto iniziale = max teorico tiro slancio)**: `compute_initial_impeto` (in `core/turn.py:130-152`) calcola l'impeto effettivo di setup come `(2 + extra_max_dice) × 6 + base_fisso + skill_bonus_slancio − impedimento`. Quindi:
- PG senza skill slancio: 2d × 6 + 2 = **14**
- PG con `+1tiro slancio`: 2d × 6 + 2 + 1 = **15**
- PG con `+1tiro slancio` + `+1dadomax slancio`: 3d × 6 + 2 + 1 = **21**

Le build con `+1dadomax slancio` (tank, arciere, lanc/giav/ascia1h con inventario) partono **6 punti sopra** i baseline e giocano sempre per primi al round 1.

### Architettura tiri: parte VARIABILE + parte FISSA

Ogni tiro ha **due valori distinti, da implementare separatamente fin dall'inizio**:
- **Variabile**: somma dei d6 tirati
- **Fissa**: tutti i bonus a somma fissa (es. il +2 base, bonus arma, modificatori skill)

Le difese agiscono in modo diverso sulle due componenti — questa separazione è strutturale, non cosmetica.

**Composizione di un attacco con arma**: i dadi del PG (1-2 d6 a scelta) sono **sempre tirati** e fanno parte della variabile; i dadi dell'arma (es. `1D6` della spada) sono **addizionali** e si sommano alla variabile; i bonus fissi del PG (+2) e dell'arma (+X) si sommano alla fissa. L'**impedimento totale** del PG (somma equip) si sottrae alla **parte variabile** (V2; *aggiornato 12/12/2026, D-072/B1 — prima: alla fissa*): se la variabile va sotto 0 resta 0 e il negativo diventa perdita di slancio.

> **Esempio 1 — Spada (1D6+2, condizionato a Forza/Agilità)**, scelta 2 dadi PG:
> - Variabile = 2 d6 (PG) + 1 d6 (spada) = **3 d6**
> - Fissa = 2 (PG) + 2 (spada) = **4**; l'impedimento si toglie alla variabile (V2)
> - Una schivata con 2 d6 +2 (max 14) deve battere 3 d6 (max 18) → riesce ~spesso ma non sempre
>
> **Esempio 2 — Mazza (+9, solo fisso)**, scelta 1 dado PG:
> - Variabile = 1 d6 (PG) — la mazza non aggiunge dadi
> - Fissa = 2 (PG) + 9 (mazza) = **11**; l'impedimento si toglie alla variabile (V2)
> - Una schivata con 2 d6 +2 (max 14) deve battere 1 d6 (max 6) → quasi sempre riesce → attacco evitato
>
> **Implicazione di design**: armi a fisso puro (mazza, balestra, giavellotto) hanno impatto enorme **se** non vengono schivate, ma sono molto schivabili. Armi con dadi propri (spade, archi) sono più affidabili nel passare la schivata ma con punte di danno più contenute.

### Round

1. Tutti i personaggi vengono ordinati per **impeto desc**
2. Parità di impeto → ordine per **slancio desc**
3. Parità anche di slancio → casuale (per ora)
4. Si gioca in ordine; round finisce quando tutti hanno giocato

### Turno (singolo personaggio)

1. **Recupero dadi azione**: ⌊(F + A + V) / 2⌋ (baseline = ⌊6/2⌋ = 3). Al **primo turno** della battaglia non c'è recupero: si parte dal pool iniziale (D-069).
2. **Slancio → Impeto**: lo slancio attuale si somma a impeto
3. **Tiro slancio**: 0-2 d6 + 2 (giocatore sceglie quanti dadi; ogni dado costa un dado azione). Con **0 dadi** lo slancio vale **2**, l'agilità (D-068). Scegliere 0 dadi risparmia dadi azione per le azioni successive del turno, **ma** comporta uno slancio basso → impeto basso al prossimo round → si gioca più tardi nei turni successivi (trade-off temporale: più potenza ora, meno priorità dopo)
4. / 5. (ordine libero) — **Movimento**: 1° esagono gratis, ogni esagono successivo costa **1 punto slancio**
4. / 5. (ordine libero) — **Azione** (es. attacco semplice): 1-2 d6 + 2 + bonus arma
6. Passa al personaggio successivo

### Attacco corpo a corpo (CaC) e difese attive

**Ordine informazione**: l'attaccante dichiara l'attacco. **Simultaneamente** e privatamente: l'attaccante sceglie quanti dadi tirare; il difensore sceglie tipo di difesa (parata / schivata / niente) e quanti dadi tirare. Le scelte vengono poi rivelate, si tira, si risolve. Nessuna delle due parti vede la scelta dell'altra prima della rivelazione.

**SCHIVATA** (difensore): tira 1-2 d6 + 2 → sottratto alla **sola parte VARIABILE** dell'attaccante (i dadi, non il fisso)
- Risultato ≤ 0: attacco schivato; |risultato| → sottratto allo **slancio dell'attaccante**
- Risultato > 0: si somma anche la parte FISSA dell'attaccante e si applicano danni col rimanente

**PARATA** (difensore): tira 1-2 d6 + 2 + **bonus arma/scudo usato per parare** → sottratto al **tiro completo** dell'attaccante (variabile + fissa)
- Risultato ≤ 0: attacco parato; |risultato| → sottratto allo **slancio dell'attaccante**
- Risultato > 0: si applicano danni col rimanente

> **Design note**: la schivata morde solo i dadi (variabile), quindi è meno efficace contro armi a forte componente fissa (mazza, balestra). La parata morde il totale ma serve un'arma/scudo idonei.

### Attacco a distanza

1. **Linea di vista (LoS)**: dal centro di **uno qualsiasi** dei 7 esagoni della basetta attaccante verso ognuno dei 7 esagoni del bersaglio. Numero di centri target visti = "visibilità" (range 0-7). Se 0 → non si può attaccare. Altri personaggi bloccano la LoS.
2. **Esagono usato**: l'esagono della basetta attaccante con la **LoS migliore** (massimo numero di centri target visti). In caso di parità lo sceglie il gioco (D-033; *aggiornato 12/12/2026, D-072/B10*).
3. **Distanza**: contata in esagoni dall'esagono usato al più vicino degli esagoni del target.
4. **Tiro**: `1-2 d6 + 2 + bonus_arma + visibilità − ⌊distanza / N_arma⌋ − slancio_target − impedimento`
   - `N_arma` è specifico dell'arma — vedi colonna `N` nella tabella armi.
5. Se risultato > 0 → danni al bersaglio

### Stati limite

- **HP = 0** → personaggio rimosso dalla board
- **Impeto = 0** → recupero dadi azione **capped a 1/turno** (indipendente da F+A+V)
- **Slancio scenderebbe sotto 0** → l'eccesso negativo si sottrae a **impeto**

### Impedimento

Ogni pezzo di equipaggiamento ha un parametro **IMPEDIMENTO** (colonna omonima nella tabella armi). L'impedimento del personaggio è la **somma** degli impedimenti di tutto l'equipaggiamento indossato/impugnato e si applica come **malus a qualunque tiro** del personaggio (sottratto dal risultato finale; va in **parte fissa**).

> *Aggiornato 12/12/2026 (D-072/B1)*: dal V2 l'impedimento si sottrae alla **parte variabile** di ogni tiro (attacco, difese, tiro di slancio); il residuo negativo diventa perdita di slancio, e sotto lo 0 di impeto (D-068 per il tiro di slancio).

La skill `−1 impedimento` si applica **per pezzo di equipaggiamento**:
- **Senza specializzazione**: riduce di 1 l'impedimento di **ogni** pezzo di equip indossato/impugnato
- **Con specializzazione `[classe oggetto]`** (es. `[armature]`): riduce di 1 solo i pezzi di quella classe
- **Con specializzazione `[oggetto specifico]`** (es. `[scudo pesante]`): riduce di 1 solo quello specifico pezzo

Acquistabile più volte (cumulative). Floor a 0 per pezzo (un equip a impedimento 0 resta a 0; ipotesi operativa, da rivalutare se serve).

### Tabella armi (`TAB_armi.docx`)

| ARMA | ATK | DIF | IMPEDIMENTO | SPECIALI | N |
|---|---|---|---|---|---|
| Pugnale | 1D6+2 | 1D6 | 0 | Lancio 0.5m | 1 |
| Spada | 1D6+2/+2 | 1D6+2 | 3 | (notazione `/` = forza/agilità) | — |
| Spada lunga 1h/2h | 1D6+2/+6 | 1d6+6 | 6 | Portata 1m | — |
| Mazza | +9 | +3 | 3 | (solo fisso) | — |
| Ascia 1h | 1D6+6 | +3 | 3 | Lancio 0.5m | 1 |
| Ascia 2h | 1D6+15 | +3 | 6 | | — |
| Lancia 2m, 1h/2h | 2D6 | +3 | 3 | Lancio 1m, Portata 2m | 2 |
| Lancia 3m, 2h | 2D6+4 | +1 | 6 | Portata 3m | — |
| Giavellotto | +6 | +1 | 3 | Lancio 1.5m, Portata 1m | 3 |
| Arco corto | 1D6+6 | — | 3 | Distanza 1.5m | 4 |
| Arco lungo | 2D6+6 | — | 6 | Distanza 2.0m | 5 |
| Balestra | +15 | — | 3 | Distanza 1.0m, Ricarica 7 | 3 |
| Scudo piccolo | +4 | 1D6+4 | 3 | | — |
| Scudo medio | +8 | 1D6+8 | 6 | | — |
| Scudo pesante | +8 | 1D6+12 | 9 | | — |
| Armatura leggera | — | RD 3 | 3 | | — |
| Armatura media | — | RD 6 | 6 | | — |
| Armatura pesante | — | RD 9 | 9 | | — |

**Legenda colonne**:
- **ATK**: contributo **addizionale** al tiro d'attacco con l'arma. I dadi qui (`1D6`, `2D6`, ecc.) sono **in aggiunta** ai 1-2 d6 base del PG; i bonus fissi si sommano alla fissa.
- **DIF**: contributo **addizionale** al tiro di parata.
- **IMPEDIMENTO**: malus a **qualunque tiro** del PG (vedi sezione Impedimento).
- **SPECIALI**: portata = CaC esteso (arma colpisce a N esagoni in mischia); lancio = arma da mischia lanciabile a distanza; distanza = arma da tiro vera e propria; ricarica = turni di setup per riusarla (es. balestra 7 turni).
- **RD** (solo armature): riduzione danno applicata ai colpi subiti.
- **N**: divisore del malus distanza per tiri ranged (`malus = ⌊distanza_esagoni / N⌋`); più alto = arma decade meno con la distanza. **`—`** = non usabile a distanza. *Numeri di prima draft proposti da Claude per l'MVP, da rifinire con playtest.*

**Notazione `/` nelle colonne ATK/DIF**:
- Per **armi a impugnatura unica** (es. Spada `1D6+2/+2`): `+X/+Y` = bonus condizionato all'abilità → `+X` se attacchi con **Forza**, `+Y` se attacchi con **Agilità**. Permette di differenziare le armi in due "stili".
- Per **armi a impugnatura variabile** ("1h/2h" nel nome — Spada lunga, Lancia 1h/2h): la `/` indica **1h vs 2h** (es. Spada lunga `1D6+2/+6` → 1h `1D6+2`, 2h `1D6+6`). DIF senza barra → uguale per entrambe le impugnature. La Lancia 1h/2h ha `2D6` senza barra perché "non cambia il bonus" tra 1h e 2h.

**Conversione metri ↔ esagoni**: **1 esagono = 0.5 m** (quindi 1m = 2 esagoni).

| Spec da tabella | Esagoni |
|---|---|
| Distanza 2.0m (Arco lungo) | 4 |
| Distanza 1.5m (Arco corto) | 3 |
| Distanza 1.0m (Balestra) | 2 |
| Lancio 1.5m (Giavellotto) | 3 |
| Lancio 1.0m (Lancia 2m) | 2 |
| Lancio 0.5m (Pugnale, Ascia 1h) | 1 |
| Portata 3m (Lancia 3m) | 6 |
| Portata 2m (Lancia 2m) | 4 |
| Portata 1m (Spada lunga, Giavellotto in CaC) | 2 |

**Significato dei range** (interpretazione operativa Claude, da rivalutare se errata):
- **Distanza** / **Lancio**: *aggiornato 12/12/2026 (D-072/B7)* — **nessuna gittata massima** (codice e manuale): il valore dà il divisore N del malus di distanza `⌊d/N⌋`; il tiro peggiora con la distanza ma si può sempre tentare con linea di vista.
- **Portata**: raggio del CaC esteso — l'arma colpisce in mischia anche oltre l'esagono adiacente, fino al range indicato (la lancia 3m colpisce a 6 esagoni in mischia).

---

## Skill system (acquisto a punti exp)

### Costi attuali

| Modificatore | Costo (exp) | Effetto |
|---|---|---|
| **−1 impedimento** | 100 | riduce di 1 il malus impedimento (vedi sezione Impedimento) |
| **+1 al tiro** | 600 | +1 alla parte fissa del tiro relativo (in base a specializzazioni) |
| **+1 dado** | 3600 | tiri **sempre** 1 dado in più sul tiro relativo (es. attacco 1-2 d6 → 2-3 d6) |
| **+1 dado massimo** | 1200 | il **tetto** dei dadi tirabili sale di 1 (es. 1-2 → 1-3); opzionale, paghi solo se decidi di usare il dado in più; tuning aperto, valorizzazione statistica non banale |

### Specializzazioni — parole

Ogni acquisto può essere combinato con **fino a 1 parola per lista** delle 4 sotto. Specializzare restringe l'applicabilità del modificatore alla combinazione scelta (più stretto = più mirato, ma stesso costo per ora).

| Lista | Parole (esempi) |
|---|---|
| **Abilità** | forza, agilità, volontà |
| **Azioni** | attaccare, parare, schivare, slancio/iniziativa |
| **Classe oggetto** | spade, scudi, armature, lance, asce, archi, balestre, … |
| **Oggetto specifico** | spada corta, arco lungo, balestra pesante, scudo leggero, … |

**Esempi di skill** (illustrativi, non bilanciati):
- `+1 al tiro [attaccare] [archi]` — 600 exp, attivo solo quando attacchi con un arco
- `−1 impedimento [armature]` — 100 exp, riduce di 1 l'impedimento di tutte le armature
- `+1 al tiro [forza] [attaccare] [spade] [spada corta]` — 600 exp, molto specifico (ma stesso costo: design da rivedere?)

### Riferimento PG da 2000 exp

Personaggio "sensato" base: spende ~600-900 exp in `−1 impedimento` per azzerare la maggioranza degli impedimenti, ~1100-1400 exp per qualche `+1 al tiro` mirato. È il target di bilanciamento informale.

---

## Ambiguità da chiarire (prima della milestone 3 — combat loop)

> Nessuna scelta unilaterale da Claude. Per Regola "logiche fornite da Valerio = vincolanti", aspetto risposta esplicita prima di codare la parte interessata.

**~~A. Ordine informativo attacco/difesa~~** — RISOLTA: scelte simultanee e private. Documentato in "Attacco corpo a corpo".

**~~B. Lettura "1-2 d6 +2" e "0-2 d6 +2"~~** — RISOLTA: "1 o 2 dadi a scelta, +2 fisso" (e "0/1/2 dadi a scelta" per slancio).

**~~C (parziale). Notazione `/` per armi a impugnatura unica~~** — RISOLTA: la barra in ATK/DIF di un'arma a impugnatura fissa indica bonus condizionato Forza/Agilità (es. Spada `1D6+2/+2` → +2 con Forza, +2 con Agilità). Resta aperta **C2**.

**~~C2. Notazione `/` per armi 1h/2h~~** — RISOLTA: per le armi versatili 1h/2h, la barra in ATK indica 1h vs 2h (es. Spada lunga `1D6+2/+6` → 1h `1D6+2`, 2h `1D6+6`). DIF senza barra → uguale per entrambe le impugnature.

**~~D. Armi a solo bonus fisso~~** — RISOLTA: i dadi della colonna ATK sono **addizionali** ai 1-2 d6 del PG. Le armi a solo `+X` (mazza, balestra, giavellotto) non aggiungono dadi, solo fisso. La schivata è più probabilmente efficace contro queste armi (meno variabile da battere). Documentato in "Composizione di un attacco con arma".

**~~E. Refuso "schivato" nella PARATA~~** — RISOLTA: refuso confermato per "parato", nessun cambiamento meccanico. Da correggere in fase di docs/UI ma irrilevante per il codice.

**~~F. Semantica skill `+1 dado` / `+1 dado massimo`~~** — RISOLTA: agiscono sui dadi del singolo tiro. Documentato in Skill system.

**~~G. Impedimento — su cosa agisce?~~** — RISOLTA: malus globale a qualunque tiro. Documentato in sezione "Impedimento".

**~~H. Esagono di partenza per distanza ranged~~** — RISOLTA: l'esagono con LoS migliore (parità → automatica, D-033). Documentato in "Attacco a distanza".

**~~I. Divisore `N_arma` per ranged~~** — RISOLTA: aggiunta colonna `N` in tabella armi con valori di prima draft proposti da Claude. Da rifinire con playtest.

**~~J. Slancio = 0 dadi~~** — RISOLTA: trade-off temporale, risparmi dadi ora ma giochi più tardi nei round successivi. Documentato in "Turno".

**~~K. Skill `−1 impedimento` senza specializzazione~~** — RISOLTA: senza specializzazione si applica a ogni pezzo; cumulativa. Documentato in "Impedimento".

**~~L. Conversione metri ↔ esagoni~~** — RISOLTA: 1 esagono = 0.5 m (1m = 2 esagoni). Tabella di conversione e interpretazione di Distanza/Lancio/Portata documentate in sezione "Tabella armi".

---

## Regole specifiche di progetto

Eredita le 10 regole del CLAUDE.md di workspace (`/Users/flaviacasini/claude-bot/sandboxes/valerio/CLAUDE.md`). In aggiunta, specifiche di questo progetto:

- **Niente codice senza OK esplicito di Valerio** — lo scaffolding parte solo dopo "vai"
- **Logiche fornite da Valerio = vincolanti**: quando lui fornisce formule (iniziativa, dadi, costi), implementarle **fedelmente**. Non "migliorare", non "semplificare", non chiedere se cambiare. Eventuali dubbi → segnalare e aspettare risposta, non scegliere unilateralmente
- **Ogni milestone deve produrre qualcosa di giocabile o visibile** — niente build silenziose di settimane. Anche se la funzionalità è parziale, deve girare e dimostrare progresso
- **Asset CC0 obbligatori** — niente asset di provenienza incerta, niente generazione AI di asset se non esplicitamente OK

---

## Note tecniche pending (da decidere a milestone)

- **Asset pack**: scegliere tra Kenney "Hexagon Pack", "Tiny Town" rivisitato, o tile da OpenGameArt → milestone 2
- **Persistenza character builder**: `localStorage` (semplice, attaccato al browser) vs file JSON scaricabile/importabile (portabile tra device) → milestone 8
- **Packaging desktop**: Tauri o Electron per fare un `.app` standalone → rimandato post-MVP, opzionale

---

## Riferimenti

**Documenti del progetto** (leggere a inizio sessione):
- `ARCHITECTURE.md` — architettura tecnica
- `DECISIONS.md` — log ADR decisioni
- `TODO.md` — piano lavori M1→M13

**Documenti autoritativi (game design)**:
- `/Users/flaviacasini/claude-bot/sandboxes/valerio/Regole_base.docx` — regole base
- `/Users/flaviacasini/claude-bot/sandboxes/valerio/TAB_armi.docx` — tabella armi

**Workspace**:
- `/Users/flaviacasini/claude-bot/sandboxes/valerio/CLAUDE.md` — regole workspace
- `/Users/flaviacasini/.claude/projects/-Users-flaviacasini-claude-bot-sandboxes-valerio/memory/MEMORY.md` — memory index

---

## Modifiche post-MVP — sessione RL bilanciamento (2026-04-30 → 2026-05-02)

> Decisioni game design prese dopo analisi RL (~13 modelli, 5000+ partite simulate).
> Le regole sotto sono **autoritative** e sostituiscono/integrano la sezione "Regole di gioco" sopra.

### M-1. Meccanica A — Asta nascosta di slancio (zona di controllo reach)

**Idea**: ogni arma da mischia "minaccia" la zona attorno al difensore entro la propria reach. Chi vuole muoversi in zona deve "battere" l'asta del difensore.

**Trigger**: il movimento di un'unità si decompone in **singoli esagoni**. Per ogni esagono che l'attaccante vuole occupare, se la basetta che vi arriverebbe è entro `reach` dalla basetta di un difensore eligibile (**distanza basetta-basetta**, come per gli attacchi — D-061, 12/12/2026; prima centro-centro, e con portata 1-2 l'asta non scattava mai), scatta un'asta.

**Difensore eligibile**:
- Vivo (HP > 0)
- Faction avversaria
- Slancio > 0 (chi non ha slancio non può biddare)
- Equipaggia un'arma da mischia con **`reach >= 1`** (regola universale — confermata 2026-05-06 da Valerio)

**Armi che attivano la zona di controllo** (tutte le melee con reach esplicita):
- Pugnale, spada, mazza, ascia 1h, ascia 2h: reach 1
- Spada lunga: reach 2
- Giavellotto: reach 2
- Lancia 2m 1h/2h: reach 4
- Lancia 3m 2h: reach 6

**Armi che NON attivano**:
- Disarmato (no weapon)
- Armi solo-ranged senza secondaria melee (arco, balestra) — in `reducer.py` `weapon.range.reach is None`

**Implementazione**: `python/hex_tactics/core/reducer.py:266` — commento "V2 (regola universale): TUTTE le armi melee con reach >= 1 triggerano l'asta".

**Procedura asta** (aggiornata post-analisi CFR — vedi `python/cfr/auction_cfr_iterated_fix.py`):
1. Attaccante e difensore scelgono **simultaneamente in privato** una puntata intera:
   - Atk: `puntata_atk ∈ [0, slancio_attuale - 1]` (deve riservare 1 slancio per il movimento)
   - Def: `puntata_def ∈ [0, slancio_attuale]`
2. **Risoluzione**: l'attaccante passa l'esagono **solo** se `puntata_atk > puntata_def` (parità → **DEFENDER vince**, atk si ferma).
3. **Spesa**:
   - Atk paga sempre **`1 + puntata_atk`** in slancio (1 fisso = costo movimento sull'esagono + bid), indipendentemente dall'esito
   - Def paga sempre `puntata_def` in slancio
4. **QUIT implicito**: se atk ha `slancio < 1` non può attivare l'asta — il movimento si ferma senza spese.

**Razionale del fix** (analisi CFR tabular, T=2000 iter):
- Regola precedente (`atk_bid >= def_bid` + atk paga solo bid) → strategia degenere: atk bida 0, def non ha incentivo a bidare, atk passa gratis. Asta inutile.
- Regola attuale (`atk_bid > def_bid` + atk paga 1 fisso + bid) → equilibrio sano:
  - 5v5 slancio: vero mind game, V_a=+0.557, entrambi mixano
  - 8v8, 10v5: atk vince economico (bida 1, def rinuncia)
  - 5v10, 3v3: atk QUIT razionale, def deter senza spese

**No dadi**: pura asta di valore (mind game).

**Frequenza**: ogni esagono in zona di controllo = 1 asta separata. Movimento attraverso 4 hex contesi = 4 aste possibili (atk paga 1 fisso ogni volta che attiva l'asta).

### M-2. Tweak D3 — Armatura pesante

| Item | RD prima | RD ora | Imp |
|---|---|---|---|
| Armatura pesante | 9 | **12** | 9 (invariato) |

Razionale: rende la pesante "specialista" — chi vuole usarla deve investire skill aggiuntive per gestire l'imp 9.
**NB**: nei test RL (v13 MaskablePPO) l'armatura pesante resta la peggiore (0.42 vs leggera 0.71). D3 è solo un primo passo, potrebbe servire ulteriore tuning.

### M-3. Bug noto da fixare — Lancia 3m

**Problema**: matematicamente rotta.
- ATK = `2D6 +0` (no fisso aggiuntivo) + IMP 6
- Fissa totale del tiro = `2 (PG) + 0 (arma) - 6 (imp) = -4`
- Damage netto medio = ~5-7 (vs RD media 6) → quasi sempre 0 dmg
- Winrate empirico in 500 partite v13: **0.23** (peggiore di tutti i 12 weapons)

**Fix applicato** (+4 al fisso: codice e manuale; *CLAUDE.md allineato il 12/12/2026, D-072/B5*):
- Aggiungere `+4` al fisso ATK → `2D6 +4` (porta fissa totale a 0, damage netto medio ~10)
- Oppure ridurre IMP a 4
- Da decidere insieme

### M-4. Verifiche RL su game balance — risultati

**Squilibri inizialmente sospettati MA SMENTITI dalla math**:
- ❌ "Arcieri troppo forti" — il difensore controlla quanto subisce con la scelta di slancio (slancio_target sottratto al tiro ranged + scudo passivo + armor RD). Math:
  - tank slancio 0 → 17 dmg/colpo (kill in 2)
  - tank slancio 14 → 3 dmg/colpo (kill in 7)
  - Bilanciato come trade-off mobilità vs sopravvivenza vs ranged.
- ❌ "Mazza troppo debole" — è OK col giocatore che sceglie 2d atk (problema solo se policy DQN sceglie 1d default).

**Squilibri confermati**:
- ✅ Lancia 3m bug numerico (sopra)
- ✅ Armatura pesante meno conveniente di leggera (anche post D3, parzialmente)
- ⚠️ Arciere "appare" troppo forte al giocatore inesperto perché non sfrutta il dilemma slancio del tank → onboarding/tutorial necessari

### M-5. Strategie emerse dal policy RL (interessanti game design)

**Dal v13 MaskablePPO** (modello migliore):
1. **Atk dice adattivo per matchup**:
   - Vs nemico schivatore (no scudo) → 1d atk (basta)
   - Vs nemico parante con scudo → 2d atk (per battere parry)
2. **Difesa adattiva**:
   - Vs armi a fisso puro (mazza) → **dodge** (blocca tutto se vince)
   - Vs armi con dadi propri (spada lunga) → **parry** (morde anche fisso)
3. **Transfer impeto→slancio (D-044)** usato massicciamente in:
   - Tank vs tank (entrambi alimentano slancio per controllo)
   - Recupero iniziativa quando in deficit
4. **Movimento multi-step**: tank chiude in 1 turno con slancio max, brucia tutto, poi parry-game.

### M-6. Decisioni NON fatte (consapevolmente)

- ~~E. Aumentare `ranged_divisor`~~: math regge, niente tweak.
- ~~B. Modificare mazza~~: design OK, era problema policy RL.
- ~~F. Abilità speciali tank (carica/sprint)~~: tank deve restare semplice. *Superato (12/12/2026, D-072/B8)*: la **carica** vale per tutti (manuale 12.1 e codice), tank compreso.

### M-7. Skill ceiling osservato

Il gioco premia il giocatore esperto. Decisioni "non ovvie" che fanno la differenza:
- Parry vs dodge in base ad arma avversaria
- Atk dice 1 vs 2 in base a difesa attesa
- Conservare slancio come scudo passivo vs spendere per mobilità
- Transfer impeto-slancio per recovery

Skill floor moderato: regole base in 30 min. Skill ceiling alto: anni di affinamento meta.

### M-8. Modello di riferimento per game balance

**`/tmp/hex_tactics_ppo_v13/best.zip`** — MaskablePPO trained 500k step con:
- Obs human-fair 148 feat (incluso bid context per meccanica A)
- D3 armatura pesante RD 12 attivo
- Random PG generation per varietà build
- Reward shaping: time penalty -0.1, truncate -25, win/loss ±10

Best wr globale 0.76 (eval 25k), final 0.66 (eval 500k).
**Da riusare come baseline** per testare ulteriori tweak game design.
