"""Distill MaskablePPO policy → MLP small per browser export.

Sprint 3 Phase 3.D.

Pipeline:
  1. Carica MaskablePPO (Stage 3 trained model)
  2. Rollout su mix team_size [2,3,4] con basic_ai opponent
  3. Salva (obs, action_probs, mask) come dataset
  4. Train MLP small (hidden=64, ~30K params) supervised su dataset
  5. Save .pt → poi export jsweights via distill_export_jsweights_lite.py

Usage:
    python -m cfr.distill_skirmish_to_mlp \
        --teacher /tmp/skirmish_stage3_4v4.zip \
        --output /tmp/skirmish_distilled.pt \
        --rollouts 2000 --epochs 30 --hidden 64
"""
from __future__ import annotations

import argparse
import os
import random
import sys
import time
from pathlib import Path
from typing import List, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.optim as optim

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from sb3_contrib import MaskablePPO
from sb3_contrib.common.wrappers import ActionMasker
from hex_tactics_env.skirmish_env import SkirmishEnv
from hex_tactics.ai.obs_features_v5 import N_FEATURES_TOTAL_V5 as N_FEATURES_TOTAL_V3

MAX_ACTIONS = 24


def mask_fn(env): return env.action_masks()


class StudentSkirmishMLP(nn.Module):
    def __init__(self, in_dim: int = N_FEATURES_TOTAL_V3, hidden: int = 64, n_layers: int = 3):
        super().__init__()
        layers = [nn.Linear(in_dim, hidden), nn.ReLU()]
        for _ in range(n_layers - 1):
            layers += [nn.Linear(hidden, hidden), nn.ReLU()]
        layers.append(nn.Linear(hidden, MAX_ACTIONS))
        self.net = nn.Sequential(*layers)

    def forward(self, x):
        return self.net(x)


def collect_dataset(teacher: MaskablePPO, n_rollouts: int, team_sizes: List[int], opponent: str = "basic_ai"):
    """Rollout con teacher per generare (obs, action_probs, mask) tuples."""
    samples = []
    for ep in range(n_rollouts):
        ts = team_sizes[ep % len(team_sizes)]
        env = SkirmishEnv(team_size=ts, opponent_kind=opponent, max_steps=400, seed=10000 + ep)
        env_masked = ActionMasker(env, mask_fn)
        obs, info = env_masked.reset()
        done = False
        while not done:
            mask = env_masked.action_masks()
            with torch.no_grad():
                # Get distribution from teacher (not just argmax)
                obs_t = torch.from_numpy(obs).float().unsqueeze(0)
                dist = teacher.policy.get_distribution(obs_t, action_masks=torch.from_numpy(mask).unsqueeze(0))
                probs = dist.distribution.probs.squeeze(0).cpu().numpy()
            samples.append((obs.copy(), probs.astype(np.float32), mask.astype(np.float32)))
            # Sample action from teacher (anche se distill su prob, action serve per env step)
            action_idx = int(np.argmax(probs))
            obs, r, done, trunc, info = env_masked.step(action_idx)
            done = done or trunc
        if (ep + 1) % 100 == 0:
            print(f"  Collected {ep+1}/{n_rollouts} episodes, total samples={len(samples)}", file=sys.stderr, flush=True)
    return samples


def train_distillation(samples, hidden: int, epochs: int, batch: int, lr: float):
    """Cross-entropy distillation: KL(teacher_probs || student_probs)."""
    obs = np.stack([s[0] for s in samples])
    target_probs = np.stack([s[1] for s in samples])
    masks = np.stack([s[2] for s in samples])
    n = len(samples)

    print(f"\nDataset: {n} samples", file=sys.stderr)
    student = StudentSkirmishMLP(hidden=hidden)
    n_params = sum(p.numel() for p in student.parameters())
    print(f"Student MLP: hidden={hidden}, params={n_params:,}", file=sys.stderr)
    opt = optim.Adam(student.parameters(), lr=lr, weight_decay=1e-5)

    obs_t = torch.from_numpy(obs).float()
    tgt_t = torch.from_numpy(target_probs).float()
    mask_t = torch.from_numpy(masks).float()

    rng = np.random.default_rng(0)
    val_split = 0.05
    n_val = int(n * val_split)
    perm = rng.permutation(n)
    val_idx, train_idx = perm[:n_val], perm[n_val:]

    t0 = time.time()
    for ep in range(epochs):
        idx = train_idx[rng.permutation(len(train_idx))]
        ep_loss, n_steps = 0.0, 0
        for i in range(0, len(idx), batch):
            ii = idx[i:i+batch]
            x = obs_t[ii]
            tgt = tgt_t[ii]
            m = mask_t[ii]
            logits = student(x)
            logits = logits.masked_fill(m < 0.5, -1e9)
            log_probs = torch.log_softmax(logits, dim=-1)
            log_probs = torch.where(torch.isnan(log_probs) | torch.isinf(log_probs),
                                    torch.zeros_like(log_probs), log_probs)
            loss = -(tgt * log_probs).sum(dim=1).mean()
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(student.parameters(), 1.0)
            opt.step()
            ep_loss += loss.item()
            n_steps += 1

        # Val
        with torch.no_grad():
            v_logits = student(obs_t[val_idx])
            v_logits = v_logits.masked_fill(mask_t[val_idx] < 0.5, -1e9)
            v_log_probs = torch.log_softmax(v_logits, dim=-1)
            v_log_probs = torch.where(torch.isnan(v_log_probs) | torch.isinf(v_log_probs),
                                       torch.zeros_like(v_log_probs), v_log_probs)
            v_loss = -(tgt_t[val_idx] * v_log_probs).sum(dim=1).mean().item()
            v_pred = v_logits.argmax(dim=-1)
            v_targ = tgt_t[val_idx].argmax(dim=-1)
            v_top1 = (v_pred == v_targ).float().mean().item()
        elapsed = time.time() - t0
        print(f"  Epoch {ep+1:>2}/{epochs}: train_loss={ep_loss/n_steps:.4f} val_loss={v_loss:.4f} top1={v_top1*100:.0f}% ({elapsed:.0f}s)",
              file=sys.stderr, flush=True)

    return student, n_params


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--teacher", required=True, help="Path .zip MaskablePPO trained")
    ap.add_argument("--output", required=True, help="Path .pt student saved")
    ap.add_argument("--rollouts", type=int, default=1500)
    ap.add_argument("--team-sizes", default="2,3,4", help="comma-separated team sizes mix")
    ap.add_argument("--opponent", default="basic_ai")
    ap.add_argument("--hidden", type=int, default=64)
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--batch", type=int, default=256)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--n-layers", type=int, default=3)
    args = ap.parse_args()

    team_sizes = [int(x) for x in args.team_sizes.split(",")]
    print(f"=== Distill MAPPO → MLP small (hidden={args.hidden}) ===", file=sys.stderr)
    print(f"Teacher: {args.teacher}", file=sys.stderr)
    print(f"Team sizes mix: {team_sizes}, opponent: {args.opponent}", file=sys.stderr)

    teacher = MaskablePPO.load(args.teacher)
    print(f"Loaded teacher: {sum(p.numel() for p in teacher.policy.parameters()):,} params", file=sys.stderr)

    print(f"\n=== Collecting {args.rollouts} rollout episodes ===", file=sys.stderr)
    samples = collect_dataset(teacher, args.rollouts, team_sizes, args.opponent)

    print(f"\n=== Training student ===", file=sys.stderr)
    student, n_params = train_distillation(samples, args.hidden, args.epochs, args.batch, args.lr)

    torch.save({
        "state_dict": student.state_dict(),
        "input_dim": N_FEATURES_TOTAL_V3,
        "hidden": args.hidden,
        "n_layers": args.n_layers,
        "variant": "skirmish_distilled",
        "keep_idx": list(range(N_FEATURES_TOTAL_V3)),  # no filtering, full V3
        "n_params": n_params,
    }, args.output)
    print(f"\nSaved {args.output}", file=sys.stderr)


if __name__ == "__main__":
    main()
