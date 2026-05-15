# Sprint 3 — AI skirmish-aware

> Pianificazione 2026-05-15 sera, sessione corrente. Obiettivo: addestrare AI ben fatta, strutturata, ottimizzata per skirmish NvN.

## Obiettivo finale

Una **AI dedicata per skirmish** (1v1 → 10v10) che:
1. **Capisce il contesto team** (non solo la singola unit, ma posizione tattica nel gruppo)
2. **Vince consistentemente vs heuristic** in tutti i formati (target: ≥75% WR in 2v2/3v3/4v4)
3. **Leggera** (target: 50-100K params, ~250-500KB inline)
4. **Veloce in inference** (target: <2 ms/decision per supportare skirmish 10v10 senza lag)
5. **Pipeline ripetibile**: ogni nuovo bilanciamento → re-train in 1 notte di compute

### Cosa NON è obiettivo
- Replicare teorema di equilibrio multi-agent perfetto (irraggiungibile)
- Performance assoluta vs Hard Full in 1v1 (già coperto dal Full attuale)
- Multi-modal coordinated team strategy ("formazioni") — Phase 4 eventuale

## Stato attuale (baseline)

- **Hard Full**: 197K params, addestrato per 1v1, in skirmish usa `pickTargetForAction` come euristica per scegliere main threat → vede SOLO main threat in obs (skirmish-blind di fatto).
- **Hard-lite (B)**: 52K params, stesso difetto skirmish-blind.
- **Easy heuristic**: completamente skirmish-blind.

In skirmish mirror i WR sono ~50/50 (sanity test), ma **nessuno gioca da team** — ogni unit ottimizza il proprio combat 1v1.

## Architettura scelta: **Unit-centric + Team aggregates** (Approach A)

### Razionale (vs alternative)
| Approach | Pro | Contro | Verdetto |
|---|---|---|---|
| **A) Unit-centric + team aggregates** | Riusa pipeline esistente, transfer learning da 1v1, decentralized execution | Non coordina formazioni complesse | **✓ Scelto** |
| B) Team-centric (1 modello per tutto il team) | Coordinazione perfetta possibile | Action space esplode (24^N), training molto lento | ✗ Troppo costoso per benefit marginale |
| C) CTDE (Centralized Training, Decentralized Execution) | Coordinato a training, scalabile a inference | Richiede framework MARL complesso (PettingZoo, ecc.) | ✗ Overkill per scope |

**A** è quanto già documentato in `CLAUDE.md` Phase 3. Ogni unit decide indipendentemente, ma vede:
- **Self obs** (5 features: HP, slancio, impeto, dadi, weaponLoaded) — invariato
- **Main threat enemy obs** (5 features) — invariato  
- **Team self aggregates** (NUOVO, ~6-8 features): #alive, HP_avg, HP_total/HP_max, slancio_avg, dist_avg_enemy_team, n_units_in_melee_range
- **Team opp aggregates** (NUOVO, ~6-8 features): idem per nemico
- **Pos_in_team rank** (NUOVO, ~3-4 features): am_most_injured, am_most_fresh, am_closest_to_enemy, am_anchor (più HP + più armor)
- Resto delle features (equip, skill, position, phase, bid) — invariato

### Stima dimensione obs space V3
153 (V2 attuale) − 60 (G8 history zero) + 18-20 (team features) = **~110-115 obs features** + 78 build = **~190 input** (vs 231 attuale).

## Fasi del piano

### Phase 3.0 — Baseline + setup (oggi, 30-60 min) ✓ in corso

1. Misurare WR Hard-lite vs Heuristic in skirmish 2v2/3v3/4v4 (50 partite per format)
2. Misurare WR Hard Full vs Heuristic idem
3. Identificare matchup problematici / pattern di gioco scarso
4. **Output**: tabella numerica baseline → metro per misurare i progressi Sprint 3

### Phase 3.1 — Design obs space V3 team-aware (1-2h)

1. Specificare le ~18 features team-aware (con normalizzazioni esplicite)
2. Implementare `obs_features_v3.py` (Python) che estende V2
3. Implementare `obsFeaturesV3.ts` (TS) — porting parità (test dump golden)
4. **Output**: nuovo obs space + parità TS↔Py validata

### Phase 3.2 — Training Deep CFR skirmish (4-6h, overnight)

1. Estendere `abstract_game.py` per stato N unit per faction
2. Curriculum learning:
   - **Warm start**: 2v2 inizializzato dai pesi del Full 1v1 attuale (transfer)
   - 2v2: 1.5k iter (~2-3h)
   - 3v3: 3k iter (~4-5h)
   - 4v4: 5k iter (~6-8h)
3. Validation periodica vs heuristic
4. **Output**: teacher network skirmish-aware salvato

**Stima compute**: 12-18h totali. Lanciare overnight su Mac M4 (CPU multi-thread per evitare overhead MPS su small batch).

### Phase 3.3 — Distillazione + eval (2h)

1. Genera dataset multi-matchup skirmish (riusa `distill_multi_dataset.py` adattato)
2. Distilla in MLP small con `distill_student_pruned.py` (input ~190, target hidden 128 → ~80K params)
3. Eval vs teacher self-play + vs heuristic vs Hard Full

### Phase 3.4 — Integrazione TS (30 min)

1. Export pesi + obs builder V3 in TS (riusa `distill_export_jsweights_lite.py`)
2. Aggiungi livello AI `'hard-skirmish'` (o sostituisci hard-lite in skirmish)
3. Build singlefile + deploy

## Metriche di successo

| Metrica | Baseline (oggi) | Target Sprint 3 |
|---|---|---|
| WR vs Heuristic 2v2 | da misurare | ≥75% |
| WR vs Heuristic 3v3 | da misurare | ≥75% |
| WR vs Heuristic 4v4 | da misurare | ≥75% |
| WR vs Hard Full in skirmish | da misurare | ≥50% (parità) |
| Inference time per decision | ~1.5 ms (Lite) | ≤2 ms |
| Bundle size add | 270KB (Lite) | ≤500KB |

## Rischi e contingency

| Rischio | Probabilità | Mitigazione |
|---|---|---|
| Curriculum non converge in 4v4 | media | Stop a 3v3, accetta perdita parziale, distill comunque |
| Transfer da 1v1 → skirmish degenera | media | Re-train da zero su 2v2 (più lungo ma sicuro) |
| Compute supera 24h | bassa | Riduci iter, usa snapshot intermedi |
| Performance distill < 80% del teacher | media | Aumenta capacity (hidden 256 invece di 128) |
| Obs space V3 rompe pipeline esistente | bassa | Mantieni V2 in parallelo per back-compat |

## Sessione corrente: Phase 3.0 (start)

Misuro baseline empirico ora.
