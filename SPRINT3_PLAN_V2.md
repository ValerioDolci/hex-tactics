# Sprint 3 v2 — AI skirmish-aware (architecture review)

> Pianificazione **rivista** dopo failure Deep CFR scratch (mirror_wr=0%) + studio approfondito della letteratura MARL su tactical games (2026-05-15 sera).
>
> Sostituisce `SPRINT3_PLAN.md` (v1).

## Stato post-failure

- Deep CFR scratch produce **mirror_wr 0%** (modello mode-collapse, peggio di random)
- Outcome Sampling MCCFR estimator troppo rumoroso per skirmish con max_depth alto
- External Sampling esplode esponenzialmente (24 azioni × depth 80)
- **Conclusione**: Deep CFR scratch non è la strada giusta per questo gioco

## Ricerca: come fanno gli altri?

### AlphaStar (StarCraft II — Google DeepMind)
- **Hierarchical action structure**: action_type → target → modifier (autoregressive)
- **Entity transformer**: ogni unit è un "token", attention impara relazioni
- Action masking esplicito sui logits invalidi
- Training con multi-agent league (snapshots vs vecchie versioni di sé stesso)

### OpenAI Five (Dota 2 — OpenAI)
- **Shared parameters** (1 net per tutti i 5 agent), **independent LSTM hidden states**
- Coordinazione **emerge gratis** da reward condiviso (no commander esplicito)
- Action factorization in 8-token sequence (riduce action space)
- Niente comunicazione esplicita tra agent

### Honor of Kings (MOBA — Tencent)
- Hierarchical: macro (imitation learning su replay umani) + micro (RL)
- Funziona per macro-strategy complessa (build orders), ma è 5v5 reali
- WR 100% vs bot bronze — ma è sfida bassa

### MAPPO paper (BAIR 2021)
> "Surprising Effectiveness of PPO in Cooperative Multi-Agent Games"
- PPO con piccole modifiche (centralized critic, action masking) batte algoritmi custom MARL nella maggior parte dei task
- Funziona pure in turn-based (Hanabi)
- Best practices empiriche:
  1. **Value normalization** (target [0,1]) — sempre utile
  2. **Centralized critic** vede joint state — improvement consistente
  3. **Death masking** (zero vector + agent ID) per agent morti
  4. **Limited data reuse** (5-10 epoch per task difficili) — controlla non-stazionarietà
  5. **Clipping conservativo** (ε piccolo) — più stabile

### Survey MARL turn-based
- DQN/PPO/QMIX dominano CTDE
- Funziona "split fight learning" (azioni attacco e difesa apprese separatamente come sub-policies)
- Sequential turn-based va modellato come MDP single-agent con self-conditioning

## Decisione architetturale

**Approccio scelto: MAPPO + shared policy + role embedding (CTDE)**.

Razionale:
1. **No al commander hierarchy** (opzione 2 originale): training a 2 livelli notoriamente instabile, command space è un latente in più da imparare. Coordinazione emerge gratis da MAPPO con reward condiviso. Park come Phase 2 fallback se MAPPO plateaus a <70%.
2. **No all'individual PPO** (opzione 3): nessun gradiente di coordinazione, plateau probabile a 50-60% WR.
3. **Sì a MAPPO** (opzione 1 modificata): pattern proven (Hanabi turn-based, SMAC, Football), pipeline mature (sb3-contrib MaskablePPO), supporta action masking nativamente.

**Reframing chiave**: il gioco è turn-based (1 unit attiva per timestep), quindi **NON è classic MARL simultaneo** — è più vicino a un single-agent MDP con self-conditioning. La shared policy gioca tutti gli N unit con obs `"sono unit i, ruolo X, team state Y, fase Z"`.

## Architettura proposta in dettaglio

### Modello (training)

```
Input (per-unit obs ~118 V3):
  ├── unit_state (5)         self HP/slancio/impeto/dadi/loaded
  ├── enemy_threat (5)       main threat
  ├── equip_self/opp (42)    one-hot weapon/offhand/armor
  ├── skills_self (7)
  ├── position (4)
  ├── phase_meta (14)        + role_embedding (8 one-hot, NEW)
  ├── bid_context (12)
  ├── fase1_context (4)
  ├── team_self (8)          aggregates
  ├── team_opp (8)           aggregates
  ├── pos_in_team (6)        rank tactico
  └── skirmish_meta (3)      is_skirmish + sizes
       ↓
   Trunk MLP shared (256, 256)
       ├── Actor head — masked logits 24 azioni
       └── (Critic head — solo training)

Critic centralizzato (training only):
  Joint state (sum of all unit obs + privileged info: opponent dice/bid)
       ↓
   Critic MLP (256, 256) → V(s)
```

**Parametri stimati**: 256 hidden × 2 layer × ~150 input ≈ **80K params** (trunk shared) + critic separato ~80K = **~160K params totali in training**. Distillati a 30-50K per browser inference.

### Action factorization (decompose 24 azioni in heads sequenziali)

Invece di una flat policy su 24 azioni, fattorizzo:
- **Head 1 — action_type** (5 macro: ATTACK, MOVE, RELOAD, DEFENSIVE, END_TURN)
- **Head 2 — target** (~10 candidati, masked)
- **Head 3 — dice_choice** (0-3, masked)
- **Head 4 — bid_amount** (0-N, per fase asta)

Solo le head rilevanti per la fase corrente sono attive. Più data-efficient (regret/value sharing tra azioni che differiscono solo per un parametro).

**NB**: trade-off complessità implementativa. **Phase 3.2 inizia con flat (24 azioni semplici), introduce factorization in Phase 3.3 se necessario**.

### CTDE training

- **Centralized critic** vede **joint state** = concat di tutti gli obs unit + privileged info (avversario dice scelte, bid puntate). Usato SOLO durante training per variance reduction.
- **Decentralized actor** vede solo l'obs della unit attiva. Usato anche a runtime.

### Reward shaping

- Step reward: `Δ(team_score)` dove team_score = (sum HP self / sum HP_max self) - (sum HP opp / sum HP_max opp)
- Terminal: ±1 per win/loss
- Niente shaping aggressivo (rischio kiting pathology)

### Role embedding (per asymmetric units)

Aggiungo all'obs un one-hot 8-dim derivato da preset_id (spadaccino, arciere, tank, lanciere, giavellottiere, balestriere, ascia1h, custom). Permette al shared policy di differenziare comportamenti per ruolo.

## Stack tecnico

| Componente | Libreria | Maturità |
|---|---|---|
| Env wrapper | `gymnasium` | maturo |
| Multi-agent harness | `pettingzoo` (AEC turn-based API) | maturo |
| Algoritmo | `sb3-contrib.MaskablePPO` | stable, action masking nativo |
| Vec env | `SubprocVecEnv(n=4)` (4 perf cores M4) | maturo |
| Distillation | torch standard (riuso Sprint 2) | nostro |
| Export browser | torch.jit → ONNX → onnxruntime-web | abbiamo Expert pipeline |

## Pitfalls identificati (Opus + ricerca)

1. **⚠ Env in Python**: il game engine è già portato in Python (`python/hex_tactics/`), MA serve Gymnasium env wrapper (Phase P11 pending in `python/TODO.md`). Senza, training rallenta 10×.
2. **⚠ Self-play collapse**: dopo curriculum vs heuristic, switch a **league play** (snapshot ogni 200K steps, 70% latest opponent / 30% past).
3. **⚠ Long episodes** (~80+ turn in 10v10): rollout default 2048 cattura <30 episodi → varianza alta. Usa `n_steps=8192, batch_size=512`.
4. **⚠ Role embedding mancante** in obs V3: aggiungerlo (8 features in più → V3 diventa 126).
5. **⚠ Death masking**: per skirmish 4v4+, alcune unit muoiono mid-episode. Quando una unit è dead, la sua obs deve essere `zero + agent_id_one_hot` per il critic.
6. **⚠ Variance reduction**: senza centralized critic, training PPO multi-agent è MOLTO rumoroso. Critic con joint state è essenziale.
7. **⚠ Time budget realistico**: 4-6 notti totali per 75% WR a 4v4. Ogni step prende setup + debug.

## Piano fasi rivisto

### Phase 3.A — Setup Gymnasium env (1-2 giorni)
- `python/hex_tactics_env/`: Gymnasium env wrapper attorno a `core/reducer.py`
- AEC turn-based API (PettingZoo)
- Action masking via `info['action_mask']`
- Test: env.reset/step funziona, partita random vs random gira
- Test: parità con TS reducer (golden)

### Phase 3.B — Setup MAPPO baseline (1 giorno)
- `python/cfr/skirmish_mappo.py`: training script con sb3-contrib MaskablePPO
- Shared trunk + action masking + centralized critic via custom callback
- Smoke test: 100K step su 2v2 → mirror_wr deve essere ~50%

### Phase 3.C — Curriculum training (2-3 notti compute)
- Stage 1: 2v2 vs heuristic, 500K-1M step → target WR ≥60%
- Stage 2: 3v3 self-play warm da Stage 1, 1-2M step → target WR ≥65%
- Stage 3: 4v4 league play, 3-5M step → target WR ≥75%

### Phase 3.D — Distillazione + integrazione (1 giorno)
- Distill trunk shared → MLP 64-128 hidden (~30K params per browser)
- Export ONNX → integrazione TS come livello AI `'skirmish'`

## Decisioni aperte (servono input Valerio)

1. **Phase 3.A — porting env Gymnasium**: conferma che è OK passare 1-2 giorni qui? Senza, training 10× più lento.
2. **Action factorization**: parto flat (più semplice) o factorized (più data-efficient ma 2× codice)? **Mia raccomandazione: flat all'inizio**.
3. **Curriculum step**: 2v2 → 3v3 → 4v4 OK, oppure aggiungere anche 5v5/8v8/10v10? **Mia raccomandazione: stop a 4v4** per Sprint 3, scaling >4v4 in Sprint 4.
4. **Tempo accettabile**: la stima 4-6 notti totali è OK per il tuo timeline o vuoi una versione "quick & dirty" (es. solo 2v2, 1 notte) per validare prima?
5. **Innovazione "leader-commander"**: scartare definitivamente o tenere come Phase 4 se MAPPO plateau? **Mia raccomandazione: scartare** — ricerca conferma che emerge gratis da MAPPO bene impostato, e sarebbe lavoro extra rischioso.

## Cosa NON facciamo (esplicitamente scartati)

- ❌ Deep CFR scratch (failure mode confermato)
- ❌ Hierarchical commander (overkill per 2-10 unit, instabile)
- ❌ Individual PPO (no coordinazione)
- ❌ AlphaStar-style entity transformer (overkill, params troppo grossi)
- ❌ OpenAI Five-style 4096 LSTM (parametri 100× più grandi del nostro budget browser)

## Prossimi step

Aspetto tue decisioni sui 5 punti aperti, poi parto con Phase 3.A (env Gymnasium). Stasera posso solo scrivere/inquadrare, training overnight serio richiede env Python pronto (1-2 giorni).

## Riferimenti

Studio basato su:
- [MAPPO paper (BAIR)](https://bair.berkeley.edu/blog/2021/07/14/mappo/)
- [MARL Comprehensive Survey (Albrecht 2024)](https://arxiv.org/html/2312.10256v2)
- [CTDE Introduction (Northeastern, 2024)](https://www.ccs.neu.edu/home/camato/publications/IntroMARL.pdf)
- [Hierarchical RL for MOBA (Honor of Kings)](https://arxiv.org/abs/1901.08004)
- [PettingZoo paper](https://arxiv.org/pdf/2009.14471)
- AlphaStar architecture (DeepMind blog)
- OpenAI Five (Dota 2 paper)
- Opus second opinion (peer review interno, 2026-05-15)
