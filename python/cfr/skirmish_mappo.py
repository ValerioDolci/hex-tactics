"""MAPPO training script per skirmish — Sprint 3 Phase 3.B.

Wraps SkirmishEnv with MaskablePPO (sb3-contrib).

Pipeline curriculum:
  Stage 1: vs random + heuristic opponent → impara basics
  Stage 2: self-play (vs snapshot) → impara tactics
  Stage 3: league play (mix snapshot recent + past) → robustness

Best practices da MAPPO BAIR paper:
  - value normalization (sb3 nativo)
  - centralized critic (qui semplificato: critic vede self obs, no privileged info per Stage 1)
  - action masking (sb3-contrib MaskablePPO)
  - limited data reuse (n_epochs=10)
  - clip conservativo (clip_range=0.2)

Usage:
    python -m cfr.skirmish_mappo --team-size 2 --total-steps 500000 --out /tmp/skirmish_v0.zip
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path
from typing import Callable, List, Optional

import numpy as np
import torch
import torch.nn as nn

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from sb3_contrib import MaskablePPO
from sb3_contrib.common.maskable.policies import MaskableActorCriticPolicy
from sb3_contrib.common.maskable.evaluation import evaluate_policy
from sb3_contrib.common.wrappers import ActionMasker
from stable_baselines3.common.vec_env import SubprocVecEnv, DummyVecEnv
from stable_baselines3.common.callbacks import CheckpointCallback, BaseCallback

from hex_tactics_env.skirmish_env import (
    SkirmishEnv, random_opponent, heuristic_opponent,
)


def mask_fn(env: SkirmishEnv) -> np.ndarray:
    """Estrae action mask da SkirmishEnv per ActionMasker."""
    return env.action_masks()


def make_env_fn(team_size: int, opponent: str, seed: int, max_steps: int = 500,
                team_size_pool=None, allow_asymmetric: bool = False,
                preset_pool=None, reward_shape_coef: float = 0.1) -> Callable[[], SkirmishEnv]:
    """Factory di env (per SubprocVecEnv).

    Stage 5: team_size_pool=[1,2,3,4,5] + allow_asymmetric=True per varietà
    massima durante training.
    preset_pool: lista di teams per curriculum (sostituisce default).
    """
    def _make():
        kwargs = dict(team_size=team_size, max_steps=max_steps, seed=seed,
                      team_size_pool=team_size_pool, allow_asymmetric=allow_asymmetric,
                      preset_pool=preset_pool, reward_shape_coef=reward_shape_coef)
        if opponent == "basic_ai":
            env = SkirmishEnv(opponent_kind="basic_ai", **kwargs)
        elif opponent == "random":
            env = SkirmishEnv(opponent_policy=random_opponent, **kwargs)
        elif opponent == "heuristic":
            env = SkirmishEnv(opponent_policy=heuristic_opponent, **kwargs)
        else:
            raise ValueError(f"Unknown opponent: {opponent}")
        env = ActionMasker(env, mask_fn)
        return env
    return _make


class WinRateCallback(BaseCallback):
    """Logga WR vs opponent ogni `eval_freq` step.
    NB: usa monitor della VecEnv per estrarre `winner` dagli info post-episode.
    """
    def __init__(self, eval_freq: int = 10000, n_eval_episodes: int = 30, verbose: int = 1):
        super().__init__(verbose)
        self.eval_freq = eval_freq
        self.n_eval_episodes = n_eval_episodes
        self.last_log = 0
        self.recent_wins = []  # rolling window
        self.history = []

    def _on_step(self) -> bool:
        # Track wins from infos
        infos = self.locals.get("infos", [])
        for info in infos:
            if "winner" in info and "self_faction" in info:
                w = info["winner"]
                self_fac = info["self_faction"]
                if w is None:
                    self.recent_wins.append(0)
                elif w == self_fac:
                    self.recent_wins.append(1)
                else:
                    self.recent_wins.append(-1)
                if len(self.recent_wins) > 200:
                    self.recent_wins = self.recent_wins[-200:]

        if self.num_timesteps - self.last_log >= self.eval_freq:
            self.last_log = self.num_timesteps
            n = len(self.recent_wins)
            if n > 0:
                win_rate = sum(1 for x in self.recent_wins if x > 0) / n
                loss_rate = sum(1 for x in self.recent_wins if x < 0) / n
                tie_rate = sum(1 for x in self.recent_wins if x == 0) / n
                self.history.append({"step": self.num_timesteps, "n_recent": n,
                                      "wr": win_rate, "lr": loss_rate, "tr": tie_rate})
                if self.verbose:
                    print(
                        f"  [step {self.num_timesteps:>8}] WR={win_rate:.0%} L={loss_rate:.0%} T={tie_rate:.0%} (last {n} eps)",
                        file=sys.stderr, flush=True,
                    )
        return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--team-size", type=int, default=2)
    ap.add_argument("--total-steps", type=int, default=500_000)
    ap.add_argument("--n-envs", type=int, default=4)
    ap.add_argument("--n-steps", type=int, default=2048, help="rollout per env")
    ap.add_argument("--batch-size", type=int, default=256)
    ap.add_argument("--n-epochs", type=int, default=10)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--clip-range", type=float, default=0.2)
    ap.add_argument("--ent-coef", type=float, default=0.01)
    ap.add_argument("--gamma", type=float, default=0.99)
    ap.add_argument("--gae-lambda", type=float, default=0.95)
    ap.add_argument("--hidden", type=int, default=128, help="hidden per layer (trunk)")
    ap.add_argument("--n-layers", type=int, default=3)
    ap.add_argument("--opponent", choices=["random", "heuristic", "basic_ai"], default="basic_ai")
    ap.add_argument("--max-steps-ep", type=int, default=500)
    ap.add_argument("--eval-freq", type=int, default=10000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", required=True)
    ap.add_argument("--checkpoint-freq", type=int, default=100_000)
    ap.add_argument("--init-from", default=None,
                    help="Path a un modello .zip salvato. Se fornito, warm start (transfer learning).")
    ap.add_argument("--team-size-pool", default=None,
                    help="comma-separated team sizes for random per-episode mix (es '1,2,3,4'). Sostituisce --team-size.")
    ap.add_argument("--asymmetric", action="store_true",
                    help="Se True, team_size_a può differire da team_size_b (es 2v3, 3v4)")
    ap.add_argument("--preset-pool-json", default=None,
                    help="Path JSON con lista di teams (per curriculum). Es: [['spadaccino'],['spadaccino','arciere']]. "
                         "Sostituisce team_size_pool/default pool.")
    ap.add_argument("--reward-shape-coef", type=float, default=0.1,
                    help="Coef Δ team_score per step. Più alto = segnale più forte per fare damage durante episodio.")
    args = ap.parse_args()

    print(f"=== MAPPO Sprint 3 Phase 3.C — team_size={args.team_size} ===", file=sys.stderr)
    print(f"  Opponent: {args.opponent}, total_steps={args.total_steps:,}, "
          f"n_envs={args.n_envs}, hidden={args.hidden}", file=sys.stderr)

    # Vec env
    team_size_pool = None
    if args.team_size_pool:
        team_size_pool = [int(x) for x in args.team_size_pool.split(",")]
        print(f"  team_size_pool = {team_size_pool}, asymmetric = {args.asymmetric}", file=sys.stderr)
    preset_pool = None
    if args.preset_pool_json:
        import json
        with open(args.preset_pool_json) as f:
            preset_pool = json.load(f)
        print(f"  preset_pool: {len(preset_pool)} teams from {args.preset_pool_json}", file=sys.stderr)
    env_fns = [make_env_fn(args.team_size, args.opponent, seed=args.seed + i,
                            max_steps=args.max_steps_ep,
                            team_size_pool=team_size_pool,
                            allow_asymmetric=args.asymmetric,
                            preset_pool=preset_pool,
                            reward_shape_coef=args.reward_shape_coef)
               for i in range(args.n_envs)]
    if args.n_envs > 1:
        venv = SubprocVecEnv(env_fns)
    else:
        venv = DummyVecEnv(env_fns)

    # Model
    policy_kwargs = dict(
        net_arch=dict(pi=[args.hidden] * args.n_layers, vf=[args.hidden] * args.n_layers),
    )
    if args.init_from:
        print(f"  Warm start da {args.init_from}", file=sys.stderr)
        model = MaskablePPO.load(
            args.init_from, env=venv,
            custom_objects={"learning_rate": args.lr, "ent_coef": args.ent_coef,
                             "clip_range": args.clip_range},
        )
    else:
        model = MaskablePPO(
            MaskableActorCriticPolicy,
            venv,
            learning_rate=args.lr,
            n_steps=args.n_steps,
            batch_size=args.batch_size,
            n_epochs=args.n_epochs,
            gamma=args.gamma,
            gae_lambda=args.gae_lambda,
            clip_range=args.clip_range,
            ent_coef=args.ent_coef,
            verbose=1,
            seed=args.seed,
            policy_kwargs=policy_kwargs,
            device="cpu",
        )

    n_params = sum(p.numel() for p in model.policy.parameters())
    print(f"  Policy: hidden={args.hidden} × {args.n_layers}, params={n_params:,}", file=sys.stderr)

    # Callbacks
    wr_cb = WinRateCallback(eval_freq=args.eval_freq, n_eval_episodes=30)
    cb_list = [wr_cb]
    if args.checkpoint_freq > 0:
        ckpt_dir = str(Path(args.out).parent / f"{Path(args.out).stem}_ckpts")
        Path(ckpt_dir).mkdir(parents=True, exist_ok=True)
        ckpt_cb = CheckpointCallback(save_freq=max(1, args.checkpoint_freq // args.n_envs),
                                     save_path=ckpt_dir, name_prefix="ckpt")
        cb_list.append(ckpt_cb)

    # Train
    t0 = time.time()
    model.learn(total_timesteps=args.total_steps, callback=cb_list, progress_bar=False)
    elapsed = time.time() - t0

    # Save
    model.save(args.out)
    print(f"\n=== Done in {elapsed:.0f}s ({elapsed/60:.1f} min) ===", file=sys.stderr)
    print(f"Saved to {args.out}", file=sys.stderr)
    print(f"\nFinal WR history:", file=sys.stderr)
    for h in wr_cb.history[-10:]:
        print(f"  step {h['step']:>8}: WR={h['wr']:.0%} L={h['lr']:.0%} T={h['tr']:.0%}", file=sys.stderr)


if __name__ == "__main__":
    main()
