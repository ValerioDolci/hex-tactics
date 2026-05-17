"""SkirmishEnv — Gymnasium env single-agent per skirmish NvN con self-play interno.

Sprint 3 Phase 3.A.

Pattern:
  - Single-agent gym env (compatibile sb3-contrib MaskablePPO)
  - Trained policy (= "self") controlla la faction "active"
  - Opponent (= snapshot del modello, o heuristic) controlla l'altra
  - Faction "active" swappato random ogni reset (per training fair su entrambe le sides)
  - Action masking via `info['action_mask']` (sb3-contrib MaskablePPO usa quello)
  - Sub-fasi (defense, bid, attacker_dice) sono step separati: l'env decide chi
    gestisce la sub-fase in base a quale faction è attiva in quel substep
  - Chance node (resolve combat) e END_TURN automatici sono auto-applicati

Action space: Discrete(MAX_ACTIONS=24). Indici nelle legal_moves correnti.
Obs space: Box(118,) = obs V3.

Reward (per "self" perspective):
  - Step: Δ team_score = (HP self / HP_max self) - (HP opp / HP_max opp), shaped per stabilità
  - Terminal: ±1 (winner) o tie-break HP (vedi terminal_reward)
"""
from __future__ import annotations

import os
import random
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import gymnasium as gym
from gymnasium import spaces

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.setrecursionlimit(20000)

from cfr.skirmish_game_model import (
    SkirmishGameModel, CFRStateMulti,
    PLAYER_A, PLAYER_B, PLAYER_CHANCE, MAX_ACTIONS,
)
from hex_tactics.ai.obs_features_v5 import N_FEATURES_TOTAL_V5 as N_FEATURES_TOTAL_V3  # V5 obs dim aliased


# Type alias per opponent policy: prende (obs, action_mask, rng) → action int
OpponentPolicyFn = Callable[[np.ndarray, np.ndarray, random.Random], int]


def random_opponent(obs: np.ndarray, mask: np.ndarray, rng: random.Random) -> int:
    """Opponent baseline: sceglie uniforme tra azioni legali."""
    legal = [i for i, m in enumerate(mask) if m > 0]
    if not legal:
        return 0
    return int(rng.choice(legal))


def heuristic_opponent(obs: np.ndarray, mask: np.ndarray, rng: random.Random) -> int:
    """Opponent banale: prima azione legale. Solo per smoke iniziale."""
    for i, m in enumerate(mask):
        if m > 0:
            return int(i)
    return 0


def basicai_opponent_via_state(state, model, rng: random.Random) -> int:
    """Opponent VERO basicAi (Python port). Usa logica game (closest enemy,
    attack > move > end_turn, defense con dice sensata, bid 0).
    Equivalente all'AI Easy live.

    NB: ricevi `state` direttamente (non solo obs+mask) → SkirmishEnv invocata
    via _advance_to_self_turn deve passare state.
    """
    from hex_tactics.ai.basic_ai import (
        ai_decide_action, ai_decide_slancio, ai_decide_attacker_dice,
        ai_decide_defense,
    )
    from hex_tactics.core.events import EventStartTurn

    gs = state.game_state
    cur_unit_id = state.current_unit_id()
    if cur_unit_id is None:
        return 0
    legal_events = model.get_legal_events(state)
    if not legal_events:
        return 0

    # Phase-specific decision via basic_ai
    phase = gs.phase
    target_event_type = None
    chosen_event_data = None

    if phase == "turn-start":
        slancio_dice = ai_decide_slancio(gs, cur_unit_id)
        target_event_type = "EventStartTurn"
        chosen_event_data = {"slancio_dice": slancio_dice, "impeto_to_slancio": 0}
    elif phase == "choosing-action":
        decided_event = ai_decide_action(gs, cur_unit_id)
        target_event_type = decided_event.__class__.__name__
        chosen_event_data = decided_event.__dict__
    elif phase == "declaring-attack":
        target_event_type = "EventChooseAttackerDice"
        chosen_event_data = {"dice_n": ai_decide_attacker_dice(gs, cur_unit_id)}
    elif phase == "awaiting-defense":
        if gs.pending_action is None:
            return 0
        defender_id = gs.pending_action.target_id
        d = ai_decide_defense(gs, defender_id)
        # Note: ai_decide_defense returns TS-compat camelCase keys
        target_event_type = "EventChooseDefense"
        chosen_event_data = {"defense_type": d.get("defenseType") or d.get("defense_type"),
                             "parry_with": d.get("parryWith") or d.get("parry_with"),
                             "dice_n": d.get("diceN") or d.get("dice_n")}
    elif phase in ("awaiting-attacker-bid", "awaiting-defender-bid"):
        target_event_type = "EventBidMovement"
        chosen_event_data = {"amount": 0}
    elif phase == "awaiting-carica":
        target_event_type = "EventChooseCarica"
        chosen_event_data = {"amount": 0}
    else:
        return 0

    # Match l'evento desiderato tra i legali
    for i, ev in enumerate(legal_events):
        if ev.__class__.__name__ != target_event_type:
            continue
        # Match dei field rilevanti (best-effort per discriminare azioni dello stesso tipo)
        match = True
        for k, v in chosen_event_data.items():
            if v is None:
                continue
            ev_val = getattr(ev, k, None)
            if ev_val is not None and ev_val != v:
                match = False
                break
        if match:
            return i
    # Fallback: random tra azioni del tipo desiderato (non la PRIMA — vedi bug
    # overnight 2026-05-16: la prima EventMove può essere mossa identità/invalida
    # → no-op → loop infinito in _advance_to_self_turn).
    candidates = [i for i, ev in enumerate(legal_events) if ev.__class__.__name__ == target_event_type]
    if candidates:
        return rng.choice(candidates)
    # Fallback ultimo: random legal (NON 0 fisso, stesso motivo).
    return rng.randrange(len(legal_events)) if legal_events else 0


class SkirmishEnv(gym.Env):
    """Gymnasium env per training MAPPO su skirmish NvN."""

    metadata = {"render_modes": []}

    def __init__(
        self,
        preset_pool: Optional[List[List[str]]] = None,
        team_size: int = 2,
        team_size_pool: Optional[List[int]] = None,
        allow_asymmetric: bool = False,
        opponent_policy: Optional[OpponentPolicyFn] = None,
        opponent_kind: str = "callback",  # "callback" | "basic_ai"
        max_steps: int = 600,
        reward_shape_coef: float = 0.1,
        seed: int = 0,
        swap_faction_each_reset: bool = True,
    ):
        """
        Args:
            preset_pool: lista di teams (una list di preset_id) tra cui pescare.
                Es: [["spadaccino","arciere"], ["tank","tank"], ...].
                Default: tutti i mix possibili dei 7 preset standard di team_size.
            team_size: N unit per faction.
            opponent_policy: fn(obs, mask, rng) → action int. Default = random.
            max_steps: limit per episodio (anti-infinite-loop).
            reward_shape_coef: coefficient per Δ team_score per step (terminal=±1
                indipendente). 0 = solo terminal (sparso).
            seed: rng iniziale per setup matchup.
            swap_faction_each_reset: se True, alterna chi è "self" (A o B) ogni reset
                per fairness training.
        """
        super().__init__()
        self.observation_space = spaces.Box(
            low=-10.0, high=10.0, shape=(N_FEATURES_TOTAL_V3,), dtype=np.float32,
        )
        self.action_space = spaces.Discrete(MAX_ACTIONS)

        self.model = SkirmishGameModel(seed=seed)
        self.team_size = team_size
        # Sprint 3 Stage 5: pool team size per random per-episode + asimmetria
        # team_size_pool=[1,2,3,4,5] → pesca random per episodio (uniform)
        # allow_asymmetric=True → team_size_a può differire da team_size_b (es. 2v3)
        self.team_size_pool = team_size_pool  # se None usa team_size fisso
        self.allow_asymmetric = allow_asymmetric
        # Pool teams costruito una volta sola: tutti i mix possibili dei 7 preset
        if preset_pool is not None:
            self.preset_pool = preset_pool
        elif team_size_pool is not None:
            # Pool dinamico: build teams per ogni team size in pool
            self.preset_pool = self._mixed_size_pool(team_size_pool)
        else:
            self.preset_pool = self._default_pool(team_size)
        self.opponent_policy = opponent_policy or random_opponent
        self.opponent_kind = opponent_kind
        self.max_steps = max_steps
        self.reward_shape_coef = reward_shape_coef
        self.swap_faction_each_reset = swap_faction_each_reset

        self.rng = random.Random(seed)
        self._step_count = 0
        self._self_faction = "A"  # quale faction è la trained policy
        self._self_player = PLAYER_A
        self._state: Optional[CFRStateMulti] = None
        self._last_team_score = 0.0
        self._reset_counter = 0
        # Eval-only: se settati, reset() forza esattamente questi due team
        # (bypassa pesca da preset_pool). Side swap continua a funzionare.
        self._fixed_team_a: Optional[List[str]] = None
        self._fixed_team_b: Optional[List[str]] = None

    def set_fixed_teams(self, team_a: List[str], team_b: List[str]) -> None:
        """Forza team_a/team_b per i prossimi reset (eval-mode)."""
        self._fixed_team_a = list(team_a)
        self._fixed_team_b = list(team_b)

    @staticmethod
    def _default_pool(team_size: int) -> List[List[str]]:
        """Pool di teams misti dai 7 preset standard."""
        from hex_tactics.data.presets import PRESETS
        all_ids = [p.id for p in PRESETS]
        # Genera ~50 mix random per varietà (deterministico via seed)
        rng = random.Random(0)
        pool = []
        for _ in range(50):
            team = [rng.choice(all_ids) for _ in range(team_size)]
            pool.append(team)
        # Aggiungi anche tutti i mirror puri
        for pid in all_ids:
            pool.append([pid] * team_size)
        return pool

    @staticmethod
    def _mixed_size_pool(team_sizes: List[int]) -> List[List[str]]:
        """Pool MOLTO esteso: per ogni team_size in pool, ~80 mix random + tutti i mirror.
        Sprint 3 Stage 5 — varietà massima per generalizzazione."""
        from hex_tactics.data.presets import PRESETS
        all_ids = [p.id for p in PRESETS]
        rng = random.Random(0)
        pool = []
        for ts in team_sizes:
            for _ in range(80):
                team = [rng.choice(all_ids) for _ in range(ts)]
                pool.append(team)
            # Mirror puri per ogni preset
            for pid in all_ids:
                pool.append([pid] * ts)
            # Bilanced: 1 di ogni preset (se team_size >= len(all_ids))
            if ts >= len(all_ids):
                pool.append(list(all_ids[:ts]))
            # Mix focalizzati (combinazioni a 2 preset)
            for pi in all_ids:
                for pj in all_ids:
                    if pi == pj:
                        continue
                    half = ts // 2
                    rest = ts - half
                    pool.append([pi] * half + [pj] * rest)
        return pool

    def _team_score(self, state: CFRStateMulti) -> float:
        """Score self-perspective ∈ [-1, +1] = HP_self/max - HP_opp/max."""
        gs = state.game_state
        opp_faction = "B" if self._self_faction == "A" else "A"
        hp_self, hp_max_self = 0, 0
        hp_opp, hp_max_opp = 0, 0
        for u in gs.units.values():
            if u.faction == self._self_faction:
                hp_self += u.hp
                hp_max_self += u.hp_max
            elif u.faction == opp_faction:
                hp_opp += u.hp
                hp_max_opp += u.hp_max
        s_self = hp_self / hp_max_self if hp_max_self > 0 else 0.0
        s_opp = hp_opp / hp_max_opp if hp_max_opp > 0 else 0.0
        return s_self - s_opp

    def _build_obs_and_mask(self) -> Tuple[np.ndarray, np.ndarray]:
        """Obs V3 per la unit attiva (perspettiva self) + action mask."""
        if self._state is None:
            return np.zeros(N_FEATURES_TOTAL_V3, dtype=np.float32), np.zeros(MAX_ACTIONS, dtype=np.int8)
        obs = self.model.obs_features(self._state, self._self_player)
        legal = self.model.legal_actions(self._state)
        mask = np.zeros(MAX_ACTIONS, dtype=np.int8)
        for a in legal:
            if 0 <= a < MAX_ACTIONS:
                mask[a] = 1
        return obs, mask

    def _advance_to_self_turn(self) -> Tuple[float, bool]:
        """Avanza l'env auto-applicando chance + opponent moves finché non è
        turno della trained policy (self) o terminale.
        Restituisce (reward_accumulated, done).
        """
        reward = 0.0
        done = False
        safety = self.max_steps
        while safety > 0 and not self.model.is_terminal(self._state):
            cur = self._state.current_player()
            # Chance / no-decision: auto-step
            if cur == PLAYER_CHANCE or cur == -1:
                self._state = self.model.step(self._state, 0)
                self._step_count += 1
                safety -= 1
                continue
            # Self turn: stop, lascia che il caller faccia step()
            if cur == self._self_player:
                break
            # Opponent turn
            if self.opponent_kind == "basic_ai":
                a_opp = basicai_opponent_via_state(self._state, self.model, self.rng)
            else:
                obs_opp = self.model.obs_features(self._state, cur)
                legal = self.model.legal_actions(self._state)
                mask = np.zeros(MAX_ACTIONS, dtype=np.int8)
                for a in legal:
                    if 0 <= a < MAX_ACTIONS:
                        mask[a] = 1
                a_opp = self.opponent_policy(obs_opp, mask, self.rng)
            # Reward shape (Δ team_score) PRIMA del move opponent (osservato da self)
            new_score = self._team_score(self._state)
            reward += (new_score - self._last_team_score) * self.reward_shape_coef
            self._last_team_score = new_score
            # Apply opponent action
            self._state = self.model.step(self._state, a_opp)
            self._step_count += 1
            safety -= 1
        if self.model.is_terminal(self._state) or self._step_count >= self.max_steps:
            done = True
            terminal = self.model.terminal_reward(self._state, self._self_player)
            # Reward terminale: ±1 (o frazionale per HP tie-break)
            reward += terminal
        return reward, done

    def reset(self, *, seed: Optional[int] = None, options: Optional[Dict] = None) -> Tuple[np.ndarray, Dict]:
        super().reset(seed=seed)
        if seed is not None:
            self.rng = random.Random(seed)
        # Eval-mode: team fissi (bypass pesca random)
        if self._fixed_team_a is not None and self._fixed_team_b is not None:
            team_a = self._fixed_team_a
            team_b = self._fixed_team_b
        # Stage 5: pesca team size random per episode (se pool definito)
        elif self.team_size_pool is not None:
            ts_a = self.rng.choice(self.team_size_pool)
            ts_b = self.rng.choice(self.team_size_pool) if self.allow_asymmetric else ts_a
            # Filtra pool per matching team size
            pool_a = [t for t in self.preset_pool if len(t) == ts_a]
            pool_b = [t for t in self.preset_pool if len(t) == ts_b]
            team_a = self.rng.choice(pool_a) if pool_a else self._mixed_size_pool([ts_a])[0]
            team_b = self.rng.choice(pool_b) if pool_b else self._mixed_size_pool([ts_b])[0]
        else:
            # Static team_size mode
            team_a = self.rng.choice(self.preset_pool)
            team_b = self.rng.choice(self.preset_pool)
        # Swap chi è "self" per training fair
        if self.swap_faction_each_reset:
            self._self_faction = "A" if self._reset_counter % 2 == 0 else "B"
        else:
            self._self_faction = "A"
        self._self_player = PLAYER_A if self._self_faction == "A" else PLAYER_B
        self._reset_counter += 1
        # Crea state
        game_seed = self.rng.randrange(2**31)
        self._state = self.model.reset_skirmish(team_a, team_b, seed=game_seed)
        self._step_count = 0
        self._last_team_score = self._team_score(self._state)
        # Auto-advance fino al primo turno self (o terminal in edge case)
        reward, done = self._advance_to_self_turn()
        if done:
            # Edge case: partita finita prima di un turno self
            obs, mask = self._build_obs_and_mask()
            return obs, {"action_mask": mask, "team_a": team_a, "team_b": team_b,
                         "self_faction": self._self_faction, "early_done": True,
                         "early_reward": reward}
        obs, mask = self._build_obs_and_mask()
        return obs, {"action_mask": mask, "team_a": team_a, "team_b": team_b,
                     "self_faction": self._self_faction}

    def step(self, action: int) -> Tuple[np.ndarray, float, bool, bool, Dict]:
        if self._state is None:
            raise RuntimeError("env.reset() not called")
        # Apply self action
        legal = self.model.legal_actions(self._state)
        if action not in legal:
            # Action invalid (shouldn't happen with masked PPO, but defensive): no-op + penalty
            # Skippa al prossimo legal action
            action = legal[0] if legal else 0
        # Δ team_score PRE move (segno opposto: self mossa cambia state)
        score_before = self._team_score(self._state)
        self._state = self.model.step(self._state, action)
        self._step_count += 1
        score_after = self._team_score(self._state)
        reward_self_move = (score_after - score_before) * self.reward_shape_coef
        self._last_team_score = score_after
        # Auto-advance fino a prossimo self turn (o terminal)
        reward_advance, done = self._advance_to_self_turn()
        reward = reward_self_move + reward_advance
        truncated = self._step_count >= self.max_steps and not self.model.is_terminal(self._state)
        obs, mask = self._build_obs_and_mask()
        info = {"action_mask": mask, "self_faction": self._self_faction}
        if done or truncated:
            info["winner"] = self._state.game_state.winner
            info["round"] = self._state.game_state.round
        return obs, float(reward), bool(done), bool(truncated), info

    def action_masks(self) -> np.ndarray:
        """Per sb3-contrib MaskablePPO compatibility (espone l'action_mask come metodo)."""
        if self._state is None:
            return np.ones(MAX_ACTIONS, dtype=np.int8)
        legal = self.model.legal_actions(self._state)
        mask = np.zeros(MAX_ACTIONS, dtype=np.int8)
        for a in legal:
            if 0 <= a < MAX_ACTIONS:
                mask[a] = 1
        return mask


# ─────────────────────────────────────────────────────────────────────────
# Smoke test
# ─────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print("=== SkirmishEnv smoke test ===\n")
    env = SkirmishEnv(team_size=2, max_steps=400, seed=42)
    print(f"obs_space: {env.observation_space}")
    print(f"action_space: {env.action_space}")

    # Random rollout
    obs, info = env.reset()
    print(f"\nReset: team_a={info['team_a']} team_b={info['team_b']} self={info['self_faction']}")
    print(f"  obs shape: {obs.shape}, mask: {info['action_mask'].sum()} legal actions")

    total_r = 0.0
    n_steps = 0
    while True:
        mask = env.action_masks()
        legal = [i for i, m in enumerate(mask) if m > 0]
        a = env.rng.choice(legal) if legal else 0
        obs, r, done, trunc, info = env.step(a)
        total_r += r
        n_steps += 1
        if done or trunc:
            print(f"\nEpisode end: step={n_steps}, total_reward={total_r:.3f}, "
                  f"winner={info.get('winner')}, round={info.get('round')}")
            break
        if n_steps > 500:
            print("safety cap")
            break

    # Bench: 50 episodi random vs random
    import time
    env2 = SkirmishEnv(team_size=2, max_steps=400, seed=1)
    t0 = time.time()
    n_eps = 50
    total_steps = 0
    for ep in range(n_eps):
        obs, info = env2.reset()
        while True:
            mask = env2.action_masks()
            legal = [i for i, m in enumerate(mask) if m > 0]
            a = env2.rng.choice(legal) if legal else 0
            obs, r, done, trunc, info = env2.step(a)
            total_steps += 1
            if done or trunc:
                break
    elapsed = time.time() - t0
    print(f"\nBench: {n_eps} episodes, {total_steps} self-steps in {elapsed:.1f}s = {total_steps/elapsed:.0f} steps/s")
    print(f"  → 1M training step in {1_000_000 / (total_steps/elapsed) / 60:.1f} min compute env (single env)")
