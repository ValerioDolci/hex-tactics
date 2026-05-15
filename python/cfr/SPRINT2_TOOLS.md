# Sprint 2 — Tool feature pruning + variant training (2026-05-15 sera)

Tool aggiunti durante la sessione di analisi/training Hard-lite (B variant).

## Pipeline

```
┌─────────────────────────┐
│ 1. analysis/            │  Feature importance via norma L1 dei pesi del 1° layer
│    feature_importance.py│  → identifica quali obs sono "morte" (es. G8 history zero)
└─────────────────────────┘
         │
         ▼
┌─────────────────────────┐
│ 2. regen_builds.py      │  Rigenera /tmp/build_*.json mancanti (preset + result.json)
└─────────────────────────┘  → unblock distill_multi_dataset
         │
         ▼
┌─────────────────────────┐
│ 3. distill_multi_       │  (script esistente) Genera dataset multi-matchup dai
│    dataset.py           │  teacher Deep CFR. Output /tmp/multi_dataset_v3.npz
└─────────────────────────┘
         │
         ▼
┌─────────────────────────┐
│ 4. distill_student_     │  Distilla student MLP con feature subset.
│    pruned.py            │  --variant FULL/A/B/C: 197K/182K/52K/17K params
└─────────────────────────┘
         │
         ▼
┌─────────────────────────┐
│ 5. distill_eval_        │  Eval variants vs teacher self-play (V_a delta).
│    variants.py          │  Su CPU per evitare overhead MPS↔CPU per batch=1.
└─────────────────────────┘
         │
         ▼
┌─────────────────────────┐
│ 6a. finetune_selfplay.py│  REINFORCE + KL regularization (anti-collapse).
│ 6b. iterated_distill.py │  AlphaZero-light: distill su mosse del vincente.
└─────────────────────────┘  → tentativi di fine-tuning C model (risultato: marginale)
         │
         ▼
┌─────────────────────────┐
│ 7. distill_export_      │  Export pesi B (o variant) → TS file con base64 inline
│    jsweights_lite.py    │  + keep_idx per filtering obs runtime.
└─────────────────────────┘  Output usato da src/ai/studentMlpWeightsLite.ts

```

## Risultati Sprint 2 (vedi DECISIONS.md D-060+)

| Variant | Input | Hidden | Params | avg|Δ| vs TT (50 partite × 17 matchup) |
|---|---|---|---|---|
| FULL | 231 | 256 | 197K | **0.081** (baseline) |
| A (–G8 history) | 171 | 256 | 182K | 0.116 |
| **B** | 123 | 128 | **52K** | **0.092** ← integrato come "Hard-lite" |
| C | 110 | 64 | 17K | 0.129 |
| C+REINFORCE puro | 110 | 64 | 17K | ❌ 0.284 (mode collapse) |
| C+REINFORCE+KL | 110 | 64 | 17K | 0.124 (marginale) |
| C+iterated distill | 110 | 64 | 17K | 0.131 (≈ neutro) |

**Lesson**: il fine-tuning self-play non migliora il C significativamente (capacity-bound).
La path migliore per AI leggere è **pruning aggressivo** delle feature + **bilanciamento input/hidden**
(B variant). Per veri miglioramenti serve un teacher esterno migliore (Sprint 3 — Deep CFR
team-aware).

## Esempi di uso

```bash
# 1. Feature importance del modello FULL attuale
/Users/flaviacasini/claude-bot/venv/bin/python3 python/cfr/analysis/feature_importance.py

# 2. Rigenera build JSON
/Users/flaviacasini/claude-bot/venv/bin/python3 python/cfr/regen_builds.py

# 3. Genera dataset (script esistente)
cd python && /Users/flaviacasini/claude-bot/venv/bin/python3 -m cfr.distill_multi_dataset \
    --root cfr/nightly_results --n 25 --out /tmp/multi_dataset_v3.npz --seed 1234

# 4. Train student variant
/Users/flaviacasini/claude-bot/venv/bin/python3 python/cfr/distill_student_pruned.py \
    /tmp/multi_dataset_v3.npz --variant B --out /tmp/student_B.pt --epochs 60

# 5. Eval (CPU)
/Users/flaviacasini/claude-bot/venv/bin/python3 python/cfr/distill_eval_variants.py \
    --variants FULL,B,C --n 50

# 6. Fine-tuning self-play (opzionale, marginale)
/Users/flaviacasini/claude-bot/venv/bin/python3 python/cfr/finetune_selfplay.py \
    --input /tmp/student_C.pt --output /tmp/student_CFT.pt --cycles 8 --lr 2e-5

# 7. Export per TS (Hard-lite)
/Users/flaviacasini/claude-bot/venv/bin/python3 python/cfr/distill_export_jsweights_lite.py \
    /tmp/student_B.pt --out src/ai/studentMlpWeightsLite.ts --label "Lite (B variant)"
```
