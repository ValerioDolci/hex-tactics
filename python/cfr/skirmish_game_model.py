"""SkirmishGameModel — variante NvN del game_model 1v1.

Differenze chiave vs game_model.py:
  - CFRState contiene LISTE di unit ids per faction (non singoli ID)
  - current_unit_id() deriva l'unit attiva da gs.turn_order[gs.current_turn_idx]
    (con override per fasi defense/bid che usano unit specifica della pending action)
  - obs_features usa build_obs_v3 (118 features team-aware)
  - reset_skirmish accetta N unit per faction con preset arbitrari

Riusa il reducer Python NATIVO (già NvN-ready).

Sprint 3 Phase 3.2 — 2026-05-15 sera.
"""
from __future__ import annotations

import os
import random
import sys
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from hex_tactics.ai.legal_moves import legal_moves
from hex_tactics.ai.obs_features_v3 import build_obs_v3, N_FEATURES_TOTAL_V3  # noqa: F401
# V4 (Sprint 3 2026-05-16): outcome-based features sperimentale, integrato in V5.
from hex_tactics.ai.obs_features_v4 import build_obs_v4, N_FEATURES_TOTAL_V4  # noqa: F401
# V5 (Sprint 3 2026-05-16 sera): V3 + V4 derivati selezionati per generalizzazione
# su build custom. 158 features. Warm start da Stage 5b via expand_policy_weights.
from hex_tactics.ai.obs_features_v5 import build_obs_v5, N_FEATURES_TOTAL_V5
from hex_tactics.core.events import (
    EventBidMovement, EventChooseAttackerDice, EventChooseCarica,
    EventChooseDefense, EventDeclareAttack, EventEndTurn, EventMove,
    EventReload, EventResolveCombat, EventStartRound, EventStartTurn,
    EventToggleDefensive, GameEvent,
)
from hex_tactics.core.hex import Offset, offset_to_axial
from hex_tactics.core.reducer import reduce
from hex_tactics.core.state import Board, GameState, create_initial_state
from hex_tactics.data.presets import get_preset, unit_from_preset

PLAYER_A = 0
PLAYER_B = 1
PLAYER_CHANCE = -2  # internal: chance node (resolve combat)
MAX_ACTIONS = 24


@dataclass
class CFRStateMulti:
    """CFR state per skirmish NvN. Tracking di TUTTI gli unit id per faction."""
    game_state: GameState
    a_unit_ids: Tuple[str, ...]
    b_unit_ids: Tuple[str, ...]
    rng_seed: int

    @property
    def phase(self) -> str:
        return self.game_state.phase

    def current_unit_id(self) -> Optional[str]:
        """Unit attiva basata sulla phase corrente."""
        gs = self.game_state
        if gs.phase == "awaiting-defense" and gs.pending_action is not None:
            return gs.pending_action.target_id
        if gs.phase == "awaiting-attacker-bid" and gs.move_in_progress is not None:
            return gs.move_in_progress.unit_id
        if gs.phase == "awaiting-defender-bid" and gs.move_in_progress is not None:
            return gs.move_in_progress.defender_id
        if gs.phase in ("turn-start", "choosing-action", "declaring-attack", "awaiting-carica"):
            if not gs.turn_order:
                return None
            return gs.turn_order[gs.current_turn_idx]
        return None

    def current_player(self) -> int:
        gs = self.game_state
        if gs.phase == "game-over":
            return -1
        if gs.phase == "resolving":
            return PLAYER_CHANCE
        uid = self.current_unit_id()
        if uid is None:
            return -1
        u = gs.units.get(uid)
        if u is None:
            return -1
        return PLAYER_A if u.faction == "A" else PLAYER_B

    def main_threat_for(self, faction: str) -> Optional[str]:
        """Trova il main threat (unit nemica più vicina/forte) per la faction.
        Usato come `agent_enemy_id` nell'obs.
        """
        gs = self.game_state
        my_unit_id = self.current_unit_id()
        my_unit = gs.units.get(my_unit_id) if my_unit_id else None
        opp_faction = "B" if faction == "A" else "A"
        opp_alive = [u for u in gs.units.values() if u.faction == opp_faction and u.alive]
        if not opp_alive:
            return None
        if my_unit is None or not my_unit.alive:
            return opp_alive[0].id
        # closest by hex distance
        from hex_tactics.core.hex import base_distance
        best = min(opp_alive, key=lambda u: base_distance(my_unit.position, u.position))
        return best.id


class SkirmishGameModel:
    """Game model NvN per Deep CFR skirmish-aware."""

    def __init__(self, seed: int = 42):
        self.rng = random.Random(seed)
        self.max_steps = 1000  # NvN può durare di più

    def reset_skirmish(
        self,
        preset_ids_a: List[str],
        preset_ids_b: List[str],
        seed: Optional[int] = None,
    ) -> CFRStateMulti:
        """Inizializza una skirmish con N unit per faction.

        Posizionamento: lineare verticale, midRow ± spacing.
        """
        if seed is None:
            seed = self.rng.randrange(2**31)
        local_rng = random.Random(seed)

        n_a = len(preset_ids_a)
        n_b = len(preset_ids_b)
        spacing = max(2, 14 // max(1, max(n_a, n_b)))
        mid_row = 7

        units = []
        for i, pid in enumerate(preset_ids_a):
            preset = get_preset(pid)
            if preset is None:
                raise ValueError(f"Preset {pid} non trovato")
            # offset verticale centrato
            off = (i - (n_a - 1) / 2.0) * spacing
            row = max(2, min(11, int(mid_row + off)))
            u = unit_from_preset(preset, "A", offset_to_axial(Offset(2, row)))
            u.id = f"A{i+1}"
            u.name = f"A{i+1}-{pid}"
            units.append(u)
        for i, pid in enumerate(preset_ids_b):
            preset = get_preset(pid)
            if preset is None:
                raise ValueError(f"Preset {pid} non trovato")
            off = (i - (n_b - 1) / 2.0) * spacing
            row = max(2, min(11, int(mid_row + off)))
            u = unit_from_preset(preset, "B", offset_to_axial(Offset(21, row)))
            u.id = f"B{i+1}"
            u.name = f"B{i+1}-{pid}"
            units.append(u)

        game_seed = local_rng.randrange(2**31)
        gs = create_initial_state(units, Board(cols=24, rows=14), game_seed)
        gs = reduce(gs, EventStartRound())

        a_ids = tuple(u.id for u in units if u.faction == "A")
        b_ids = tuple(u.id for u in units if u.faction == "B")
        return CFRStateMulti(game_state=gs, a_unit_ids=a_ids, b_unit_ids=b_ids, rng_seed=game_seed)

    def is_terminal(self, state: CFRStateMulti) -> bool:
        # Round limit più stretto (12 era anche default training Sprint 1) per
        # forzare conclusioni rapide ed evitare stalemate dominanti.
        return state.game_state.phase == "game-over" or state.game_state.round > 12

    def terminal_reward(self, state: CFRStateMulti, player: int) -> float:
        """Reward in [-1, +1]. Tie-break gerarchico per evitare reward=0 troppo
        frequente in skirmish (problema osservato: 82% tie con random play).

        Order: winner declarato > # unit alive delta > HP totale delta > tie-penalty.

        2026-05-16 (anti-stallo): tie senza damage = -0.3 per ENTRAMBI i lati
        (penalty inazione), HP delta scalato a ±0.9 (era ±0.5). Forza il modello
        a non rimanere immobile per evitare reward 0.
        """
        if not self.is_terminal(state):
            return 0.0
        winner = state.game_state.winner
        units_a = [u for u in state.game_state.units.values() if u.faction == "A"]
        units_b = [u for u in state.game_state.units.values() if u.faction == "B"]
        n_a_alive = sum(1 for u in units_a if u.alive)
        n_b_alive = sum(1 for u in units_b if u.alive)
        hp_a = sum(u.hp for u in units_a)
        hp_b = sum(u.hp for u in units_b)
        hp_max_total = sum(u.hp_max for u in units_a + units_b) or 1

        if winner is not None:
            a_won = winner == "A"
            return (+1.0 if a_won else -1.0) if player == PLAYER_A else (-1.0 if a_won else +1.0)

        if n_a_alive != n_b_alive:
            a_won = n_a_alive > n_b_alive
            r = +1.0 if a_won else -1.0
            return r if player == PLAYER_A else -r

        # # alive uguale: tie-break su HP totale (segnale forte, scaled ±0.9)
        # 2026-05-16 (revised): rimossa tie penalty -0.3, creava local optimum
        # "always end turn". Affidarsi a time penalty in env step + hp_delta scaled.
        hp_delta = hp_a - hp_b
        if abs(hp_delta) < 1e-6:
            return 0.0
        # Scaled in [-0.9, +0.9] per dare segnale forte ma sotto winner declarato
        r = max(-0.9, min(0.9, 0.9 * hp_delta / hp_max_total * 4))
        return r if player == PLAYER_A else -r

    def legal_actions(self, state: CFRStateMulti) -> List[int]:
        cur = state.current_player()
        if cur == -1:
            return [0]
        if cur == PLAYER_CHANCE:
            return [0]
        unit_id = state.current_unit_id()
        if unit_id is None:
            return [0]
        moves = legal_moves(state.game_state, unit_id)
        n = min(len(moves), MAX_ACTIONS)
        return list(range(n))

    def get_legal_events(self, state: CFRStateMulti) -> List[GameEvent]:
        cur = state.current_player()
        if cur in (-1, PLAYER_CHANCE):
            return []
        unit_id = state.current_unit_id()
        if unit_id is None:
            return []
        moves = legal_moves(state.game_state, unit_id)
        return moves[:MAX_ACTIONS]

    def step(self, state: CFRStateMulti, action: int) -> CFRStateMulti:
        """Applica un'azione, gestendo auto-resolve sul chance node."""
        gs = state.game_state
        # Chance node: auto-resolve
        if state.current_player() == PLAYER_CHANCE:
            new_gs = reduce(gs, EventResolveCombat())
            return CFRStateMulti(game_state=new_gs, a_unit_ids=state.a_unit_ids,
                                 b_unit_ids=state.b_unit_ids, rng_seed=state.rng_seed)
        # Decision: applica l'evento
        events = self.get_legal_events(state)
        if not events:
            # No-op: stato anomalo, finisci turno
            new_gs = reduce(gs, EventEndTurn())
            return CFRStateMulti(game_state=new_gs, a_unit_ids=state.a_unit_ids,
                                 b_unit_ids=state.b_unit_ids, rng_seed=state.rng_seed)
        if action < 0 or action >= len(events):
            action = 0
        ev = events[action]
        new_gs = reduce(gs, ev)
        return CFRStateMulti(game_state=new_gs, a_unit_ids=state.a_unit_ids,
                             b_unit_ids=state.b_unit_ids, rng_seed=state.rng_seed)

    def obs_features(self, state: CFRStateMulti, player: int) -> np.ndarray:
        """Obs V3 per il player (visto dalla unit corrente)."""
        unit_id = state.current_unit_id()
        # Se non c'è una unit corrente (raro, edge case), usa il primo della faction
        if unit_id is None:
            ids = state.a_unit_ids if player == PLAYER_A else state.b_unit_ids
            if ids:
                unit_id = ids[0]
        faction = "A" if player == PLAYER_A else "B"
        # Se unit corrente è dell'altra faction (es. defender in awaiting-defense),
        # usa comunque la prospettiva del player corrente
        u = state.game_state.units.get(unit_id) if unit_id else None
        if u and u.faction != faction:
            # Riusa la unit del player anche se l'azione è dell'altro (info set fairness)
            ids = state.a_unit_ids if player == PLAYER_A else state.b_unit_ids
            unit_id = ids[0] if ids else unit_id

        enemy_id = state.main_threat_for(faction)
        try:
            # V5 = V3 (one-hot equipment) + V4 derivati selezionati.
            obs = build_obs_v5(
                state=state.game_state,
                agent_faction=faction,
                agent_unit_id=unit_id,
                agent_enemy_id=enemy_id,
                enforce_simultaneous_privacy=True,
            )
            return obs.astype(np.float32)
        except Exception:
            return np.zeros(N_FEATURES_TOTAL_V5, dtype=np.float32)


# Smoke test
if __name__ == "__main__":
    model = SkirmishGameModel(seed=42)
    state = model.reset_skirmish(
        preset_ids_a=["spadaccino", "arciere"],
        preset_ids_b=["tank", "arciere"],
    )
    print(f"Initial state: phase={state.phase}, current_player={state.current_player()}")
    print(f"  A units: {state.a_unit_ids}")
    print(f"  B units: {state.b_unit_ids}")
    print(f"  Current unit: {state.current_unit_id()}")
    print(f"  Legal actions: {model.legal_actions(state)}")
    print(f"  Obs shape: {model.obs_features(state, PLAYER_A).shape}")

    # Simulate 30 random steps
    rng = random.Random(0)
    for i in range(30):
        if model.is_terminal(state):
            break
        legal = model.legal_actions(state)
        a = rng.choice(legal) if legal else 0
        state = model.step(state, a)
        if i % 10 == 0:
            print(f"  step {i}: phase={state.phase} cur={state.current_player()} unit={state.current_unit_id()}")
    print(f"\nFinal: phase={state.phase} winner={state.game_state.winner} round={state.game_state.round}")
    print(f"  Reward A={model.terminal_reward(state, PLAYER_A):.2f}")
