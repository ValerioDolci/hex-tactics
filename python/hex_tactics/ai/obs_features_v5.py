"""
Observation v5 — V3 + selected V4 derivati per generalizzazione (Sprint 3, 2026-05-16 sera).

Razionale (post feature importance analysis):
- V3 (118 feat) → Stage 5b funziona benissimo: equipment one-hot dà lookup discreto efficace
- V4 (114 feat) → solo 21/114 features attive, derivate continue meno efficaci per i preset standard
- V5 = V3 (mantengo tutto) + V4 derivati alto valore = best of both worlds:
  * One-hot identità weapon (V3 G3/G4) → strategia "if weapon=mazza"
  * Outcome derivati (V4 G2/G5) → generalizzazione su build custom

Layout V5 (158 features):
  G1-G14 V3 invariati                  (118)
  G2v4  self_combat_derived            (12)  ← V4 G2
  G5v4  enemy_main_combat_derived      (12)  ← V4 G5
  G7v4  position_relative_signed       (2)   ← V4 G7 dq+dr signed
  G8v4  engagement                     (4)   ← V4 G8
  G9v4  enemy_roster_secondary         (5)   ← V4 G9
  G12v4 nearest_ally                   (5)   ← V4 G12

Totale: 118 + 12 + 12 + 2 + 4 + 5 + 5 = 158

Warm start tecnica (per Stage 5b → V5):
- Espando il primo layer linear da (118 × hidden) a (158 × hidden)
- Copia primi 118 colonne dai pesi 5b
- Zero-init le 40 colonne nuove
- Modello parte già come 5b, RL impara gradualmente a sfruttare le nuove features
"""
from __future__ import annotations
from typing import List, Optional
import numpy as np

from hex_tactics.core.state import GameState
from hex_tactics.entities.unit import Unit
from hex_tactics.ai.obs_features_v3 import (
    build_obs_v3, N_FEATURES_TOTAL_V3,
)
from hex_tactics.ai.obs_features_v4 import (
    _combat_derived, _position_relative, _engagement,
    _enemy_secondary, _nearest_ally,
    N_COMBAT_DERIVED, N_ENGAGEMENT, N_ENEMY_SECONDARY, N_NEAREST_ALLY,
)

# Dimensioni gruppi aggiunti vs V3
N_V5_EXTRA = (
    N_COMBAT_DERIVED +   # self combat 12
    N_COMBAT_DERIVED +   # enemy combat 12
    2 +                  # position rel signed (dq, dr)
    N_ENGAGEMENT +       # 4
    N_ENEMY_SECONDARY +  # 5
    N_NEAREST_ALLY       # 5
)
# = 12 + 12 + 2 + 4 + 5 + 5 = 40

N_FEATURES_TOTAL_V5 = N_FEATURES_TOTAL_V3 + N_V5_EXTRA  # 118 + 40 = 158


def _position_relative_signed_only(state: GameState, me: Optional[Unit],
                                   enemy: Optional[Unit]) -> List[float]:
    """Solo dq, dr signed (gli altri già in V3 G6)."""
    if me is None or enemy is None or not me.alive or not enemy.alive:
        return [0.0, 0.0]
    dq = (enemy.position.q - me.position.q) / 24.0
    dr = (enemy.position.r - me.position.r) / 14.0
    return [max(-1.0, min(1.0, dq)), max(-1.0, min(1.0, dr))]


def build_obs_v5(
    state: GameState,
    agent_faction: str,
    agent_unit_id: str,
    agent_enemy_id: Optional[str] = None,
    enforce_simultaneous_privacy: bool = True,
) -> np.ndarray:
    """Costruisce vettore obs V5 (158 features)."""
    # V3 base (118) — keyword-only after *
    obs_v3 = build_obs_v3(
        state, agent_faction, agent_unit_id, agent_enemy_id,
        enforce_simultaneous_privacy=enforce_simultaneous_privacy,
    )

    # V4 derivati selezionati
    me = state.units.get(agent_unit_id)
    enemy = state.units.get(agent_enemy_id) if agent_enemy_id else None
    extras: List[float] = []
    extras.extend(_combat_derived(me))                              # 12
    extras.extend(_combat_derived(enemy))                           # 12
    extras.extend(_position_relative_signed_only(state, me, enemy)) # 2
    extras.extend(_engagement(state, me))                           # 4
    extras.extend(_enemy_secondary(state, me, enemy))               # 5
    extras.extend(_nearest_ally(state, me))                         # 5

    if len(extras) != N_V5_EXTRA:
        raise RuntimeError(
            f"V5 extras length mismatch: got {len(extras)} expected {N_V5_EXTRA}"
        )

    out = np.concatenate([obs_v3, np.asarray(extras, dtype=np.float32)])
    if len(out) != N_FEATURES_TOTAL_V5:
        raise RuntimeError(
            f"V5 total length mismatch: got {len(out)} expected {N_FEATURES_TOTAL_V5}"
        )
    return out.astype(np.float32)


__all__ = ["build_obs_v5", "N_FEATURES_TOTAL_V5", "N_V5_EXTRA"]
