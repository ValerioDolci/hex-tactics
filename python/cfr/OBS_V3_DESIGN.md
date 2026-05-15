# Obs Space V3 — Design team-aware (Sprint 3 Phase 3.1)

> Design documento per nuovo observation space dedicato a skirmish NvN.
> Estende V2 (153 features, 1v1-only) con feature aggregate del team self e
> team opp + posizione tattica relativa nel team.

## Principi di design

1. **Ortogonalità**: feature team aggregate NON duplicano info di self/enemy single
2. **Normalizzazione**: tutte in [0, 1] o [-1, 1] (per stabilità training)
3. **Robustezza al cambio N**: stesse feature funzionano per 1v1, 2v2, ..., 10v10
4. **Backward compat**: include un flag is_skirmish (0 in 1v1, 1 in NvN) per permettere all'AI di "switch" comportamento
5. **Niente storia partita**: come V2 (la G8 history era zero-padded e l'abbiamo eliminata in Sprint 2)

## Layout V3

### Riuso completo da V2 (93 features = 153 - 60 G8 history)

| Gruppo V2 | Count | Note |
|---|---|---|
| G1 self_stats | 5 | hp, slancio, impeto, dadi, weaponLoaded |
| G2 enemy_stats (main threat) | 5 | hp, slancio, impeto, dadi, alive |
| G3 equip_self | 21 | one-hot weapon+offhand+armor |
| G4 equip_enemy (main threat) | 21 | idem |
| G5 skills_self_derived | 7 | imp, +1tiro × 4, +1dado, +1dadomax |
| G6 position vs main threat | 4 | dist, vis, ≤1, ≤4 |
| G7 phase_meta | 14 | fase one-hot + round + pa |
| ~~G8 history~~ | ~~60~~ | **RIMOSSA** (era zero-padded) |
| G9 bid_context | 12 | asta movimento |
| G10 fase1_context | 4 | stance + delta_carica |
| **Subtotale V2 ridotto** | **93** | |

### Nuovo: Team aggregates (NvN-aware)

| Gruppo V3 NEW | Count | Features | Normalizzazione |
|---|---|---|---|
| G11 team_self | 8 | n_alive_norm, hp_avg_norm, hp_total_frac, slancio_avg_norm, impeto_avg_norm, dist_avg_to_opp, n_in_melee_threat, n_with_loaded_weapon | tutti [0,1] |
| G12 team_opp | 8 | idem per faction nemica | tutti [0,1] |
| G13 pos_in_team | 6 | am_most_injured, am_most_fresh, am_closest_enemy, am_anchor_tank, am_main_dps, rank_hp_norm | binari + 1 normalizzato |
| G14 skirmish_meta | 3 | is_skirmish (1 se N>1), team_size_norm (N/10), opp_team_size_norm | semantic |
| **Subtotale NEW** | **25** | | |

### Totale obs V3
**93 (V2 ridotto) + 25 (team-aware) = 118 obs features** + 78 build = **196 input dim**.

(vs V2 = 153 + 78 = 231. Quindi V3 risparmia 35 features ed è più espressivo.)

## Specifica dettagliata gruppi NEW

### G11 team_self (8 features)

| Idx | Feature | Computazione | Normalizzazione |
|---|---|---|---|
| 0 | `n_alive_norm` | # unit alive faction self | / 10 (max team size) |
| 1 | `hp_avg_norm` | mean(unit.hp) per unit alive faction self | / 20 (max HP per unit) |
| 2 | `hp_total_frac` | sum(unit.hp) / sum(unit.hpMax) per faction self | già in [0,1] |
| 3 | `slancio_avg_norm` | mean(unit.slancio) per unit alive | / 30 (max teorico) |
| 4 | `impeto_avg_norm` | mean(unit.impeto) per unit alive | / 30 |
| 5 | `dist_avg_to_opp` | mean su unit alive: min dist a unit opp alive | / 20 (mappa max dist) |
| 6 | `n_in_melee_threat` | # unit self con almeno 1 unit opp in reach (≤1 hex) | / 10 |
| 7 | `n_with_loaded_weapon` | # unit self con weaponLoaded (per ranged) | / 10 |

### G12 team_opp (8 features)
Identico a G11 ma calcolato sulla faction opp.

### G13 pos_in_team (6 features) — flag tattici sull'unit corrente

| Idx | Feature | True se | Tipo |
|---|---|---|---|
| 0 | `am_most_injured` | self.hp = min(team_self.hp) | binario |
| 1 | `am_most_fresh` | self.hp = max(team_self.hp) | binario |
| 2 | `am_closest_enemy` | self.dist_to_opp = min(team_self.dist_to_opp) | binario |
| 3 | `am_anchor_tank` | self ha shield_pesante o armatura_pesante (o offhand=scudo+armor!=leggera) | binario |
| 4 | `am_main_dps` | self.weapon è arma alta-damage (mazza, ascia_2h, balestra) | binario |
| 5 | `rank_hp_norm` | rank della propria HP nel team / (n_alive - 1) — 0 = più ferito, 1 = più sano | [0,1] |

### G14 skirmish_meta (3 features)

| Idx | Feature | Valore | Normalizzazione |
|---|---|---|---|
| 0 | `is_skirmish` | 1 se total team_size ≥ 2 (quindi è NvN), 0 in 1v1 | binario |
| 1 | `team_size_self_norm` | N self | / 10 |
| 2 | `team_size_opp_norm` | N opp | / 10 |

## Edge cases

| Caso | Comportamento |
|---|---|
| Team self vuoto (game over self) | Tutti G11 = 0, am_* = 0 |
| Team opp vuoto (vittoria self) | Idem G12 |
| 1v1 (N=1) | G11/G12 valgono ma equivalenti a self/enemy. is_skirmish=0 → AI usa pattern 1v1 |
| Unit non alive | Esclusi da medie e counters |
| Edge case: tutti unit team a HP_max (`am_most_injured` ambiguo) | Usa indice del primo trovato (deterministico per ordine) |

## Backward compat

- V3 contiene 93 features V2 (quelle non-history) + 25 NEW = 118 obs
- Ordine: prima i 93 V2 (mantenuti contigui per riuso parziale del modello), poi 25 NEW
- Modello distillato V3 può essere "warm started" dai pesi V2 prendendo solo le 93 features comuni (transfer learning)

## Implementazione

### Python: `python/hex_tactics/ai/obs_features_v3.py`

- Riusa `obs_features_v2.py` per le 93 features comuni
- Aggiunge `team_aggregates(state, faction)` e `pos_in_team(state, unit)` come funzioni pure
- Esporta `build_obs_v3(state, agent_faction, agent_unit_id, agent_enemy_id) -> np.ndarray[118]`

### TS: `src/ai/obsFeaturesV3.ts`

- Stessa logica del Python (porting parità)
- Test golden TS↔Py via dump 50 stati casuali con seed fisso

### Test parità

- `tests/parity/obs_v3_parity.test.ts` confronta 50 stati: ogni feature deve matchare entro ε=1e-6

## Action space

**Invariato vs V2**: 24 azioni discrete. Le azioni sono già "per-unit" (single dispatch ogni turno → modello unit-centric naturale). Nessuna modifica.

## Reward / value

Per Deep CFR: ricompensa terminale +1/-1 sul total faction wins (non per unit). Stesso scheme di 1v1.

## Domande aperte (decisione richiesta a Valerio)

1. **`am_anchor_tank` definizione esatta**: usare HP/HPmax >= 0.7 + has_shield, oppure equip-based (armor=pesante o offhand=scudo_pesante)? Mia preferenza: equip-based (più stabile durante la partita).
2. **`am_main_dps` definizione**: lista hardcoded armi "high damage" (mazza, ascia_2h, balestra) o calcolata da damage attesa? Hardcoded più semplice, ma fragile se aggiungi armi.
3. **Curriculum learning step size**: 1v1 → 2v2 → 4v4? oppure 2v2 → 3v3 → 4v4 (saltando 1v1 perché già abbiamo Hard Full)? 
4. **Team aggregates includono anche quelli a slancio 0?** Se uno è "esausto" probabilmente sì (è ancora vivo e influenza il combat passivo). Mia preferenza: include tutti gli alive.
