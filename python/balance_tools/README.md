# Balance tools — overnight test 2026-05-16

Tool per testare il balance del game a parità di budget exp con vari livelli di skill.

## Setup

Definisce un sistema **costo base PG** (1000 exp di "essere in campo") + tier ladder:

| Tier | Skill exp | Costo totale |
|---|---|---|
| `_lite` | 0 (gear basic, no armor) | **1000** |
| `_med` (preset standard) | ~2000 | **3000** |
| `_high` | ~4000 | **5000** |
| `_elite` | ~6000 | **7000** |

I preset extra sono iniettati via monkey-patch di `get_preset()` (no modifica al codice game).

## Uso

```bash
cd python
python3 balance_tools/eval_overnight_balance.py
# → /tmp/overnight_balance_results.json
python3 balance_tools/balance_summary.py
# → stampa report sintetico
python3 balance_tools/analyze_overnight.py
# → breakdown per matchup, separazione valid/suspect
```

## Risultati overnight 2026-05-16 (Stage 5b distilled)

Ultima run: 223 matchup × 30 ep, 6 sospetti residui (2.7%), avg WR 22%.

Pattern emersi:
- **Lite_stack ingiocabile**: 93% dei match con 5+ lite finiscono in tie (stalla per no armor + 0 skill)
- **Tier ranking**: lite ≪ med ≈ high < elite
- **Quality > Quantity**: 2 high mix vs 3 med mix = 90% (quality batte)
- **1 elite vs 4 lite ranged**: 50% (perfectly balanced — interessante per game design)

## Bug fix collegati

L'overnight ha rivelato un bug in `basicai_opponent_via_state` (`hex_tactics_env/skirmish_env.py`):
- Il fallback restituiva sempre il primo `EventMove` legale, che per certi mix preset era un no-op (mossa identità) → loop infinito in `_advance_to_self_turn()` → match terminava in tie prima del primo turno self.
- Fix: fallback `rng.choice(candidates)` invece di `return i` su prima trovata.

Bug colpiva 26% dei matchup con team grandi + mix tier (specialmente ranged).
