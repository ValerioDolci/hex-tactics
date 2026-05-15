"""Deep CFR per skirmish NvN — Sprint 3 Phase 3.2 (TENTATIVO FALLITO 2026-05-15).

⚠ STATUS: questo trainer NON FUNZIONA per skirmish (mode collapse, mirror_wr=0%
dopo 15 iter). Outcome Sampling estimator è troppo rumoroso per max_depth alto;
External Sampling esplode esponenzialmente con 24 azioni. Sprint 3 v2 ha scartato
Deep CFR scratch in favore di MAPPO (sb3-contrib MaskablePPO) — vedi SPRINT3_PLAN_V2.md.

File mantenuto come traccia del tentativo per non rifarlo. Se vuoi riprovare,
i bug noti sono:
  1. _outcome_sample regret formula a varianza altissima per turn-based deep
  2. strategy_net diverge dal regret matching average sui sample rumorosi
  3. eval era sbagliato (vs random, ma policy net random init perde lo stesso)

Architettura Sprint 3 v2: MAPPO + shared policy + role embedding (CTDE) + action
masking + centralized critic + curriculum learning. Vedi SPRINT3_PLAN_V2.md.

────────── Documentazione originale tentativo ──────────


Outcome Sampling MCCFR scratch su SkirmishGameModel + obs V3.

Pipeline:
  1. Init RegretNet[A], RegretNet[B] (118 input, 24 output)
  2. Init StrategyNet (output: average policy → student da distillare)
  3. for t in 1..T:
       a. for K traversals: outcome_sample(state, traverser=A, t)
       b. train RegretNet[A] su buffer[A]
       c. for K traversals: outcome_sample(state, traverser=B, t)
       d. train RegretNet[B] su buffer[B]
       e. train StrategyNet su strategy_buffer
  4. Save: RegretNet[A], RegretNet[B], StrategyNet, training stats

Multi-process:
  Le K traversals di un cycle sono embarrassingly parallel se ogni worker
  ha una copia della NN read-only. Usa multiprocessing.Pool con N=4 worker.

Save dei net per Phase 3.3 (distillation).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.optim as optim

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.setrecursionlimit(20000)

from cfr.skirmish_game_model import (
    SkirmishGameModel, CFRStateMulti,
    PLAYER_A, PLAYER_B, PLAYER_CHANCE, MAX_ACTIONS,
)
from hex_tactics.ai.obs_features_v3 import N_FEATURES_TOTAL_V3

DEVICE = torch.device("cpu")  # multi-thread + batch=1 → CPU vince su MPS


# ─────────────────────────────────────────────────────────────────────────
# Networks (parametrizzato su n_features=118)
# ─────────────────────────────────────────────────────────────────────────

class MLP(nn.Module):
    def __init__(self, in_dim: int, hidden: int, out_dim: int):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(in_dim, hidden), nn.ReLU(), nn.LayerNorm(hidden),
            nn.Linear(hidden, hidden), nn.ReLU(), nn.LayerNorm(hidden),
            nn.Linear(hidden, hidden), nn.ReLU(), nn.LayerNorm(hidden),
            nn.Linear(hidden, out_dim),
        )

    def forward(self, x):
        return self.net(x)


def make_legal_mask(legal_actions: List[int]) -> np.ndarray:
    mask = np.zeros(MAX_ACTIONS, dtype=np.float32)
    for a in legal_actions:
        if 0 <= a < MAX_ACTIONS:
            mask[a] = 1.0
    return mask


def predict_regret(net: nn.Module, obs: np.ndarray, mask: np.ndarray) -> np.ndarray:
    with torch.no_grad():
        x = torch.from_numpy(obs).float().unsqueeze(0)
        r = net(x).squeeze(0).numpy()
        r[~mask.astype(bool)] = 0.0
    return r


def regret_matching(regret: np.ndarray, mask: np.ndarray) -> np.ndarray:
    pos = np.maximum(regret, 0.0)
    pos[~mask.astype(bool)] = 0.0
    s = pos.sum()
    if s > 1e-9:
        return pos / s
    n_legal = int(mask.sum())
    out = np.zeros(MAX_ACTIONS, dtype=np.float32)
    if n_legal == 0:
        out[0] = 1.0
    else:
        out[mask.astype(bool)] = 1.0 / n_legal
    return out


# ─────────────────────────────────────────────────────────────────────────
# Buffers
# ─────────────────────────────────────────────────────────────────────────

@dataclass
class RegretSample:
    obs: np.ndarray
    regrets: np.ndarray
    mask: np.ndarray
    iter_t: int


@dataclass
class StrategySample:
    obs: np.ndarray
    strategy: np.ndarray
    mask: np.ndarray
    iter_t: int


class Buffer:
    def __init__(self, max_size: int):
        self.max_size = max_size
        self.data: List = []

    def add(self, sample):
        if len(self.data) >= self.max_size:
            # FIFO eviction (replace random for variance, FIFO for stability)
            self.data.pop(0)
        self.data.append(sample)

    def __len__(self):
        return len(self.data)


# ─────────────────────────────────────────────────────────────────────────
# Trainer
# ─────────────────────────────────────────────────────────────────────────

class SkirmishDeepCFRTrainer:
    def __init__(
        self,
        preset_ids_a: List[str],
        preset_ids_b: List[str],
        hidden: int = 128,
        regret_buf_size: int = 50_000,
        strategy_buf_size: int = 50_000,
        max_depth: int = 200,
        seed: int = 42,
    ):
        self.preset_ids_a = preset_ids_a
        self.preset_ids_b = preset_ids_b
        self.hidden = hidden
        self.max_depth = max_depth
        self.seed = seed

        self.model = SkirmishGameModel(seed=seed)
        # 2 RegretNet (uno per traverser A e B)
        self.regret_nets = [
            MLP(N_FEATURES_TOTAL_V3, hidden, MAX_ACTIONS),
            MLP(N_FEATURES_TOTAL_V3, hidden, MAX_ACTIONS),
        ]
        # 1 StrategyNet (average policy condivisa — la useremo per distillation)
        self.strategy_net = MLP(N_FEATURES_TOTAL_V3, hidden, MAX_ACTIONS)

        self.regret_bufs = [Buffer(regret_buf_size), Buffer(regret_buf_size)]
        self.strategy_buf = Buffer(strategy_buf_size)

        self.iter_t = 0
        # Per stat: tracking convergenza
        self.history = []

    def _outcome_sample(
        self,
        state: CFRStateMulti,
        traverser: int,
        depth: int,
        rng: random.Random,
    ) -> float:
        """Outcome Sampling MCCFR — sample 1 azione per traverser e opponent.
        Veloce, single-pass per turno. Regret stimato via formula standard:
          regret[a*] = (1 - sigma[a*]) * value
          regret[a≠a*] = -sigma[a] * value
        Linear weighting (iter_t) per ridurre varianza dei primi sample.
        """
        if depth >= self.max_depth or self.model.is_terminal(state):
            return self.model.terminal_reward(state, traverser)

        cur = state.current_player()
        if cur == PLAYER_CHANCE or cur == -1:
            new_state = self.model.step(state, 0)
            return self._outcome_sample(new_state, traverser, depth + 1, rng)

        legal = self.model.legal_actions(state)
        mask = make_legal_mask(legal)

        if cur == traverser:
            obs = self.model.obs_features(state, traverser)
            regret = predict_regret(self.regret_nets[traverser], obs, mask)
            sigma = regret_matching(regret, mask)
            a = int(rng.choices(range(MAX_ACTIONS), weights=sigma + 1e-12, k=1)[0])
            new_state = self.model.step(state, a)
            value = self._outcome_sample(new_state, traverser, depth + 1, rng)
            regrets = np.zeros(MAX_ACTIONS, dtype=np.float32)
            for ai in range(MAX_ACTIONS):
                if not mask[ai]:
                    continue
                if ai == a:
                    regrets[ai] = (1.0 - sigma[ai]) * value
                else:
                    regrets[ai] = -sigma[ai] * value
            self.regret_bufs[traverser].add(RegretSample(
                obs=obs.copy(), regrets=regrets, mask=mask.copy(), iter_t=self.iter_t,
            ))
            return value
        else:
            opponent = 1 - traverser
            obs = self.model.obs_features(state, opponent)
            regret = predict_regret(self.regret_nets[opponent], obs, mask)
            sigma = regret_matching(regret, mask)
            self.strategy_buf.add(StrategySample(
                obs=obs.copy(), strategy=sigma.copy(), mask=mask.copy(), iter_t=self.iter_t,
            ))
            a = int(rng.choices(range(MAX_ACTIONS), weights=sigma + 1e-12, k=1)[0])
            new_state = self.model.step(state, a)
            return self._outcome_sample(new_state, traverser, depth + 1, rng)

    def _external_sample(
        self,
        state: CFRStateMulti,
        traverser: int,
        depth: int,
        rng: random.Random,
        branching_cap: int = 3,
    ) -> float:
        """External Sampling MCCFR (NON USATO — troppo lento per skirmish).
        Mantenuto per riferimento. Default = Outcome Sampling via _outcome_sample.
        """
        if depth >= self.max_depth or self.model.is_terminal(state):
            return self.model.terminal_reward(state, traverser)

        cur = state.current_player()
        if cur == PLAYER_CHANCE or cur == -1:
            new_state = self.model.step(state, 0)
            return self._external_sample(new_state, traverser, depth + 1, rng, branching_cap)

        legal = self.model.legal_actions(state)
        mask = make_legal_mask(legal)

        if cur == traverser:
            obs = self.model.obs_features(state, traverser)
            regret = predict_regret(self.regret_nets[traverser], obs, mask)
            sigma = regret_matching(regret, mask)

            # Decidi quali azioni esplorare. Strategy: TOP-k per sigma + sample
            # extra dalla coda con probabilità (per esplorazione iniziale).
            legal_actions = [a for a in legal if a < MAX_ACTIONS]
            if len(legal_actions) <= branching_cap:
                explore = legal_actions
            else:
                # Top-k per sigma
                top_k = sorted(legal_actions, key=lambda a: -sigma[a])[:branching_cap - 1]
                # Aggiungi 1 random tra i restanti per esplorazione (se early training)
                rest = [a for a in legal_actions if a not in top_k]
                explore = top_k + ([rng.choice(rest)] if rest else [])

            # Compute action-values via recursion
            action_values = {a: 0.0 for a in legal_actions}
            for a in explore:
                new_state = self.model.step(state, a)
                action_values[a] = self._external_sample(
                    new_state, traverser, depth + 1, rng, branching_cap
                )

            # Per azioni non esplorate: stima 0 (conservativa) o copia da media
            # NB: fallback bias verso 0 può creare regret negativo eccessivo.
            # Soluzione: usa expected value (media azioni esplorate) come proxy.
            if len(explore) < len(legal_actions):
                avg_explored = np.mean([action_values[a] for a in explore])
                for a in legal_actions:
                    if a not in explore:
                        action_values[a] = avg_explored

            # Expected value (sigma-weighted)
            ev = sum(sigma[a] * action_values[a] for a in legal_actions)

            # Counterfactual regret: regret[a] = action_values[a] - ev
            regrets = np.zeros(MAX_ACTIONS, dtype=np.float32)
            for a in legal_actions:
                regrets[a] = action_values[a] - ev

            self.regret_bufs[traverser].add(RegretSample(
                obs=obs.copy(), regrets=regrets, mask=mask.copy(), iter_t=self.iter_t,
            ))
            return ev
        else:
            # Opponent: sample 1 azione + log per strategy
            opponent = 1 - traverser
            obs = self.model.obs_features(state, opponent)
            regret = predict_regret(self.regret_nets[opponent], obs, mask)
            sigma = regret_matching(regret, mask)

            self.strategy_buf.add(StrategySample(
                obs=obs.copy(), strategy=sigma.copy(), mask=mask.copy(), iter_t=self.iter_t,
            ))

            a = int(rng.choices(range(MAX_ACTIONS), weights=sigma + 1e-12, k=1)[0])
            new_state = self.model.step(state, a)
            return self._external_sample(new_state, traverser, depth + 1, rng, branching_cap)

    def _new_initial_state(self, rng: random.Random) -> CFRStateMulti:
        seed = rng.randrange(2**31)
        return self.model.reset_skirmish(self.preset_ids_a, self.preset_ids_b, seed=seed)

    def _train_regret_net(self, traverser: int, batch: int = 256, epochs: int = 4) -> float:
        net = self.regret_nets[traverser]
        buf = self.regret_bufs[traverser]
        if len(buf) < batch:
            return 0.0
        # Linear CFR weighting: peso = iter_t
        opt = optim.Adam(net.parameters(), lr=1e-3, weight_decay=1e-5)
        rng_shuf = np.random.default_rng(self.iter_t * 100 + traverser)
        total_loss, n_steps = 0.0, 0
        for _ in range(epochs):
            idx = rng_shuf.permutation(len(buf))
            for i in range(0, len(buf), batch):
                samples = [buf.data[j] for j in idx[i:i+batch]]
                xs = torch.from_numpy(np.stack([s.obs for s in samples])).float()
                tgt = torch.from_numpy(np.stack([s.regrets for s in samples])).float()
                w = torch.tensor([s.iter_t for s in samples], dtype=torch.float32).unsqueeze(1)
                # Mask: solo errore su azioni legali
                masks = torch.from_numpy(np.stack([s.mask for s in samples])).float()
                pred = net(xs)
                err = (pred - tgt) * masks
                # Linear weighting (regret di iter più alto pesa di più)
                loss = (w * err.pow(2).sum(dim=1, keepdim=True)).mean()
                opt.zero_grad()
                loss.backward()
                torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
                opt.step()
                total_loss += loss.item()
                n_steps += 1
        return total_loss / max(1, n_steps)

    def _train_strategy_net(self, batch: int = 256, epochs: int = 2) -> float:
        net = self.strategy_net
        buf = self.strategy_buf
        if len(buf) < batch:
            return 0.0
        opt = optim.Adam(net.parameters(), lr=1e-3, weight_decay=1e-5)
        rng_shuf = np.random.default_rng(self.iter_t)
        total_loss, n_steps = 0.0, 0
        for _ in range(epochs):
            idx = rng_shuf.permutation(len(buf))
            for i in range(0, len(buf), batch):
                samples = [buf.data[j] for j in idx[i:i+batch]]
                xs = torch.from_numpy(np.stack([s.obs for s in samples])).float()
                tgt = torch.from_numpy(np.stack([s.strategy for s in samples])).float()
                masks = torch.from_numpy(np.stack([s.mask for s in samples])).float()
                w = torch.tensor([s.iter_t for s in samples], dtype=torch.float32).unsqueeze(1)
                logits = net(xs)
                logits = logits.masked_fill(masks < 0.5, -1e9)
                log_probs = torch.log_softmax(logits, dim=-1)
                log_probs = torch.where(torch.isnan(log_probs) | torch.isinf(log_probs),
                                        torch.zeros_like(log_probs), log_probs)
                loss = -(w * (tgt * log_probs).sum(dim=1, keepdim=True)).mean()
                opt.zero_grad()
                loss.backward()
                torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
                opt.step()
                total_loss += loss.item()
                n_steps += 1
        return total_loss / max(1, n_steps)

    def train(self, n_iter: int, traversals_per_iter: int, log_every: int = 5,
              save_path: Optional[str] = None):
        rng = random.Random(self.seed + 12345)
        t0 = time.time()
        for t in range(1, n_iter + 1):
            self.iter_t = t
            # Traverser A
            for _ in range(traversals_per_iter):
                state = self._new_initial_state(rng)
                self._outcome_sample(state, PLAYER_A, depth=0, rng=rng)
            loss_a = self._train_regret_net(PLAYER_A)
            # Traverser B
            for _ in range(traversals_per_iter):
                state = self._new_initial_state(rng)
                self._outcome_sample(state, PLAYER_B, depth=0, rng=rng)
            loss_b = self._train_regret_net(PLAYER_B)
            # Strategy
            loss_s = self._train_strategy_net()

            if t % log_every == 0 or t == 1:
                elapsed = time.time() - t0
                eval_metrics = self._eval_quick(n_games=10, rng=rng)
                self.history.append({
                    "iter": t, "loss_a": loss_a, "loss_b": loss_b, "loss_s": loss_s,
                    "mirror_wr": eval_metrics["mirror_wr"],
                    "vs_h_wr": eval_metrics["vs_heuristic_wr"],
                    "h_vs_s_wr": eval_metrics["heuristic_vs_self_wr"],
                    "buf_a": len(self.regret_bufs[0]),
                    "buf_b": len(self.regret_bufs[1]),
                    "buf_s": len(self.strategy_buf),
                    "elapsed": elapsed,
                })
                print(
                    f"[iter {t:>4d}] loss_a={loss_a:.3f} loss_b={loss_b:.3f} loss_s={loss_s:.3f} "
                    f"mirror={eval_metrics['mirror_wr']:.0%} "
                    f"vs_h={eval_metrics['vs_heuristic_wr']:.0%}/{eval_metrics['heuristic_vs_self_wr']:.0%} "
                    f"bufs={len(self.regret_bufs[0])}/{len(self.regret_bufs[1])}/{len(self.strategy_buf)} "
                    f"elapsed={elapsed:.0f}s",
                    file=sys.stderr, flush=True,
                )
                if save_path:
                    self.save(save_path)

    def _policy_action(self, net: nn.Module, state: CFRStateMulti, rng: random.Random) -> int:
        """Sample azione dalla policy del net (softmax masked) per la unit corrente."""
        cur = state.current_player()
        if cur < 0:
            return 0
        legal = self.model.legal_actions(state)
        mask = make_legal_mask(legal)
        obs = self.model.obs_features(state, cur)
        with torch.no_grad():
            logits = net(torch.from_numpy(obs).float().unsqueeze(0)).squeeze(0).numpy()
        logits[~mask.astype(bool)] = -1e9
        e = np.exp(logits - logits.max())
        p = e / e.sum() if e.sum() > 0 else mask / mask.sum()
        return int(rng.choices(range(MAX_ACTIONS), weights=p + 1e-12, k=1)[0])

    def _heuristic_action(self, state: CFRStateMulti, rng: random.Random) -> int:
        """Fallback heuristic semplice: prima azione DECLARE_ATTACK, poi MOVE,
        poi prima azione legale. Usato come baseline opponent stable."""
        events = self.model.get_legal_events(state)
        if not events:
            return 0
        # Cerca attack
        for i, ev in enumerate(events):
            if hasattr(ev, '__class__') and ev.__class__.__name__ == 'EventDeclareAttack':
                return i
        # Cerca move
        for i, ev in enumerate(events):
            if hasattr(ev, '__class__') and ev.__class__.__name__ == 'EventMove':
                return i
        return 0

    def _play_one(self, fn_a, fn_b, rng: random.Random) -> float:
        """Simula 1 partita. fn_a, fn_b prendono (state, rng) → action int."""
        state = self._new_initial_state(rng)
        depth = 0
        while not self.model.is_terminal(state) and depth < self.max_depth:
            cur = state.current_player()
            if cur == PLAYER_CHANCE or cur == -1:
                state = self.model.step(state, 0)
                depth += 1
                continue
            fn = fn_a if cur == PLAYER_A else fn_b
            a = fn(state, rng)
            state = self.model.step(state, a)
            depth += 1
        return self.model.terminal_reward(state, PLAYER_A)

    def _eval_quick(self, n_games: int, rng: random.Random) -> dict:
        """Eval multi-metric: mirror (deve essere ~50%) + vs heuristic (vero progress)."""
        # Strategy net policy fn
        s_fn = lambda st, r: self._policy_action(self.strategy_net, st, r)
        # Mirror: net A vs net B (entrambe regret nets)
        ra_fn = lambda st, r: self._policy_action(self.regret_nets[PLAYER_A], st, r)
        rb_fn = lambda st, r: self._policy_action(self.regret_nets[PLAYER_B], st, r)
        h_fn = lambda st, r: self._heuristic_action(st, r)

        # Mirror strategy vs strategy
        wins_mir = sum(1 for _ in range(n_games) if self._play_one(s_fn, s_fn, rng) > 0)
        # Strategy vs heuristic (target: WR alta = AI ha imparato qualcosa di concreto)
        wins_vs_h = sum(1 for _ in range(n_games) if self._play_one(s_fn, h_fn, rng) > 0)
        # Heuristic vs strategy (sym check, dovrebbe essere ~complementare)
        wins_h_vs_s = sum(1 for _ in range(n_games) if self._play_one(h_fn, s_fn, rng) > 0)

        return {
            "mirror_wr": wins_mir / max(1, n_games),
            "vs_heuristic_wr": wins_vs_h / max(1, n_games),
            "heuristic_vs_self_wr": wins_h_vs_s / max(1, n_games),
        }

    def save(self, path: str):
        torch.save({
            "regret_a": self.regret_nets[PLAYER_A].state_dict(),
            "regret_b": self.regret_nets[PLAYER_B].state_dict(),
            "strategy": self.strategy_net.state_dict(),
            "history": self.history,
            "config": {
                "preset_ids_a": self.preset_ids_a,
                "preset_ids_b": self.preset_ids_b,
                "hidden": self.hidden,
                "n_features": N_FEATURES_TOTAL_V3,
                "max_actions": MAX_ACTIONS,
                "iter_t": self.iter_t,
            },
        }, path)


# ─────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preset-a", default="spadaccino,arciere", help="comma-separated preset id (faction A)")
    ap.add_argument("--preset-b", default="tank,arciere", help="comma-separated preset id (faction B)")
    ap.add_argument("--n-iter", type=int, default=20)
    ap.add_argument("--traversals", type=int, default=20)
    ap.add_argument("--hidden", type=int, default=128)
    ap.add_argument("--max-depth", type=int, default=150)
    ap.add_argument("--log-every", type=int, default=2)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    a_ids = args.preset_a.split(",")
    b_ids = args.preset_b.split(",")
    print(f"Skirmish {len(a_ids)}v{len(b_ids)}: A={a_ids} B={b_ids}", file=sys.stderr)
    print(f"  hidden={args.hidden} obs_dim={N_FEATURES_TOTAL_V3} actions={MAX_ACTIONS}", file=sys.stderr)
    print(f"  n_iter={args.n_iter} traversals/iter={args.traversals} max_depth={args.max_depth}", file=sys.stderr)

    trainer = SkirmishDeepCFRTrainer(
        preset_ids_a=a_ids,
        preset_ids_b=b_ids,
        hidden=args.hidden,
        max_depth=args.max_depth,
        seed=args.seed,
    )
    trainer.train(n_iter=args.n_iter, traversals_per_iter=args.traversals,
                  log_every=args.log_every, save_path=args.out)
    print(f"\nDone. Saved to {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
