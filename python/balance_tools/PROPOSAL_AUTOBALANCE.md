# Proposta — pipeline automatizzata di balance analysis

## Il problema

Vogliamo testare automaticamente se il sistema di costi/skill/PG produce
matchup bilanciati per budget exp ∈ [2000, 10000]. Due sub-problemi:

1. **Spazio esplosivo**: 7 archetipi × ~5 tier × N×M team_size × tutti gli
   accoppiamenti = milioni di combinazioni. Non testabili.
2. **Costo base PG sconosciuto**: senza un valore di "costo base" calibrato,
   non possiamo confrontare build a parità di budget. È un parametro libero
   del game design.

## Strategia in 3 fasi

### Fase 1 — Calibrazione "costo base PG"

**Obiettivo**: trovare un valore di costo base che rende il sistema bilanciato
(WR vicino a 50% nei matchup iso-cost, no archetype dominante).

**Approccio**:
- Test 4-5 candidati costo base ∈ {500, 1000, 1500, 2000, 3000}
- Per ogni candidato: sweep di matchup standard (N vs M iso-cost) su un
  subset rappresentativo di archetipi
- Metrica: **balance score** = combinazione di
  - % match con WR ∈ [40%, 60%] (bilanciati)
  - dispersione WR (std dev) tra matchup
  - % match decisivi (tie < 30%)

**Output**: tabella "costo base → balance score" + suggerimento ottimale.

Note metodologica importante: con AI-vs-AI vediamo molti tie (lo studente
stalla). Per misurare bene servirebbe:
- (a) cap round più basso (es. 8) per forzare combat, OR
- (b) usare basic_ai come opponent (asimmetrico ma metrico più chiaro), OR
- (c) introdurre randomness nelle decisioni (deterministic=False) per
      diversificare gli esiti

### Fase 2 — Build canoniche (riduzione dello spazio)

**Obiettivo**: definire un set di ~20-30 build standardizzate che coprono
i casi d'uso reali del gioco, evitando la combinatoria esplosiva.

**Approccio**:
- Per ogni archetipo (7): definire 3-4 tier "tematici" (es. "pure melee",
  "skill di parata", "mobilità", "1-shot heavy")
- 7 × 4 = ~28 build canoniche
- Eval ogni coppia di build (28 choose 2 = 378 matchup) — gestibile

**Vantaggio**: ogni build è game-realistica (non random), e i risultati
parlano un linguaggio comprensibile al designer ("la build heavy spada
batte la mobile?").

### Fase 3 — Sweep automatizzato per budget bucket

**Obiettivo**: per ogni budget ∈ {2000, 3000, 5000, 7000, 10000}, generare
team realistici a parità di budget e misurare l'equità.

**Approccio**:
- Per ogni budget, generare top-N (~10) composizioni "ragionevoli":
  - Stesso archetipo, diversi tier
  - Mix archetipi balanced (melee+ranged+tank)
  - Quality vs quantity (1 elite vs N base)
- Eval iso-cost cross-comp (10 choose 2 = 45 matchup per budget)
- Totale: 5 budget × 45 = 225 matchup (gestibile in ~5 min con n_eps=20)

**Output**: heatmap "comp A vs comp B" per ogni budget, con codifica colore
WR. Designer vede a colpo d'occhio dove c'è squilibrio.

## Implementazione proposta

```
python/balance_tools/
├── pipeline.py          # entry point: orchestra le 3 fasi
├── calibration.py       # Fase 1: trova costo base ottimale
├── canonical_builds.py  # Fase 2: definisce le 28 build standardizzate
├── budget_sweep.py      # Fase 3: matchup matrix per budget
├── metrics.py           # balance score, dispersione, % tie/decisivi
└── reports.py           # genera markdown + (futuro) heatmap PNG
```

**Tempo dev**: ~6-8h codice + setup.
**Tempo eval**: ~30-60 min per run completa (3 fasi).

## Limiti noti (essere onesti con Valerio)

1. **Lo Stage 5b/5c è opponent imperfetto**: AI-vs-AI stalla → tie inflazionati.
   Per analisi più affidabile servirebbe AI con esplorazione (stochastic) o
   cap round ridotto.

2. **Le skill ad-hoc che ho definito per i tier _high/_elite NON sono game
   design ufficiale**: sono test ipotetici. I risultati dipendono
   pesantemente da quali skill scegli per i tier reali del gioco.

3. **Il "costo base PG" è una scelta di design che richiede contesto umano**:
   l'output dello script non è autorità ("il costo migliore è X"), ma
   evidenza ("con costo X il sistema produce Y% match bilanciati").

## Domande aperte per Valerio

1. **Skill catalog dei tier alti**: vuoi definire tu le skill ufficiali per
   un "PG forte" (es. 5000 exp) e "PG d'elite" (7000-10000)? Oppure
   esplorare automaticamente quali skill bilanciano meglio?

2. **Cap massimo budget**: 10000 exp è realistico o eccessivo per il game?
   (Default attuale UI = 4000 per faction → max 2-4 PG standard).

3. **Modalità test**: AI-vs-AI (più realistico ma stallo), basic_ai (più
   metrico ma asimmetrico), o entrambi?

4. **Priorità**: vuoi che cominci con Fase 1 (calibrazione costo base)
   o Fase 2 (build canoniche)?

5. **Forzante per ridurre tie**: cap round 8 in eval (al costo di sacrificare
   strategie lente come tank vs tank)?
