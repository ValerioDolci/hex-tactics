"""Imitation Learning warm-start su features V4.

Step 1 del curriculum revised (Sprint 3, 2026-05-16):
  1. Gather dataset (obs_v4, action_basic_ai, mask) da basic_ai self-play
  2. Train MaskablePPO policy via supervised cross-entropy (masked) → clona basic_ai
  3. Salva .zip → usata come --init-from per il MAPPO curriculum

Rationale: cold-start RL fallisce (modello impara "evasion policy" locale).
Cloning basic_ai (aggressivo, attacca sempre il nemico più vicino) dà policy
iniziale ragionevole. Da lì RL può raffinare verso vittorie reali invece di
stallare su tie.

Usage:
    python -m cfr.imitation_v4 \
        --episodes 2000 --epochs 30 --hidden 192 --batch 256 --lr 3e-4 \
        --out /tmp/imitation_v4.zip
"""
from __future__ import annotations
import argparse, os, sys, time, random
from typing import List
import numpy as np
import torch
import torch.nn as nn

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.setrecursionlimit(20000)

from sb3_contrib import MaskablePPO
from sb3_contrib.common.maskable.policies import MaskableActorCriticPolicy
from sb3_contrib.common.wrappers import ActionMasker
from stable_baselines3.common.vec_env import DummyVecEnv

from hex_tactics_env.skirmish_env import (
    SkirmishEnv, basicai_opponent_via_state,
)
from cfr.skirmish_game_model import (
    SkirmishGameModel, PLAYER_A, PLAYER_B, PLAYER_CHANCE, MAX_ACTIONS,
)


def mask_fn(env):
    return env.action_masks()


def gather_dataset(n_episodes: int, preset_pool, seed: int = 42):
    """Rollout basic_ai vs basic_ai, salva (obs_v4, action_basic_ai, mask)
    dal punto di vista di entrambi i lati ad ogni step decisionale.

    Returns: (obs_arr [N,114], action_arr [N], mask_arr [N,24])
    """
    obs_list, act_list, mask_list = [], [], []
    rng = random.Random(seed)
    model = SkirmishGameModel(seed=seed)
    for ep in range(n_episodes):
        team_a, team_b = rng.choice(preset_pool), rng.choice(preset_pool)
        state = model.reset_skirmish(team_a, team_b, seed=seed + ep * 1000)
        opp_rng = random.Random(seed + ep * 7919)
        steps = 0
        while not model.is_terminal(state) and steps < 1500:
            cur = state.current_player()
            if cur == PLAYER_CHANCE or cur == -1:
                state = model.step(state, 0)
                steps += 1
                continue
            # Cattura obs + action dal punto di vista del player corrente
            obs = model.obs_features(state, cur).astype(np.float32)
            legal = model.legal_actions(state)
            mask = np.zeros(MAX_ACTIONS, dtype=np.int8)
            for a in legal:
                if 0 <= a < MAX_ACTIONS:
                    mask[a] = 1
            # Action ground truth: basic_ai decision
            act = basicai_opponent_via_state(state, model, opp_rng)
            if 0 <= act < MAX_ACTIONS and mask[act] > 0:
                obs_list.append(obs)
                act_list.append(act)
                mask_list.append(mask.copy())
            # Step game con quell'azione
            state = model.step(state, act)
            steps += 1
        if (ep + 1) % 100 == 0:
            print(f"  Episode {ep+1}/{n_episodes}, samples so far: {len(obs_list)}", file=sys.stderr, flush=True)
    obs_arr = np.stack(obs_list)
    act_arr = np.asarray(act_list, dtype=np.int64)
    mask_arr = np.stack(mask_list).astype(np.float32)
    return obs_arr, act_arr, mask_arr


def train_imitation(obs_arr, act_arr, mask_arr, hidden: int, n_layers: int,
                    epochs: int, batch: int, lr: float, seed: int = 42):
    """Crea MaskablePPO + train policy supervised (masked CE)."""
    print(f"\n=== Training imitation: {len(obs_arr)} samples, {epochs} epochs ===", file=sys.stderr)
    # Costruisco un dummy env per inizializzare MaskablePPO con la giusta obs space
    def _make():
        return ActionMasker(SkirmishEnv(team_size=1, opponent_kind='basic_ai',
                                        max_steps=200, seed=seed,
                                        preset_pool=[['spadaccino'], ['spadaccino']]),
                            mask_fn)
    venv = DummyVecEnv([_make])
    policy_kwargs = dict(net_arch=dict(pi=[hidden] * n_layers, vf=[hidden] * n_layers))
    model = MaskablePPO(
        MaskableActorCriticPolicy, venv,
        learning_rate=lr, n_steps=128, batch_size=batch, n_epochs=1,
        verbose=0, seed=seed, policy_kwargs=policy_kwargs, device='cpu',
    )
    policy = model.policy
    n_params = sum(p.numel() for p in policy.parameters())
    print(f"Policy params: {n_params:,}", file=sys.stderr)

    obs_t = torch.from_numpy(obs_arr).float()
    act_t = torch.from_numpy(act_arr).long()
    mask_t = torch.from_numpy(mask_arr).float()
    n = len(obs_t)
    n_val = int(n * 0.05)
    rng = np.random.default_rng(seed)
    perm = rng.permutation(n)
    val_idx, train_idx = perm[:n_val], perm[n_val:]

    opt = torch.optim.Adam(policy.parameters(), lr=lr, weight_decay=1e-5)
    t0 = time.time()
    for ep in range(epochs):
        idx = train_idx[rng.permutation(len(train_idx))]
        ep_loss, n_steps, correct = 0.0, 0, 0
        for i in range(0, len(idx), batch):
            ii = idx[i:i+batch]
            x = obs_t[ii]
            y = act_t[ii]
            m = mask_t[ii]
            # Get policy distribution
            dist = policy.get_distribution(x, action_masks=m)
            logits = dist.distribution.logits
            log_probs = torch.log_softmax(logits, dim=-1)
            log_probs = torch.where(torch.isnan(log_probs) | torch.isinf(log_probs),
                                    torch.zeros_like(log_probs), log_probs)
            # CE on target action
            loss = -log_probs.gather(1, y.unsqueeze(1)).squeeze(1).mean()
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(policy.parameters(), 1.0)
            opt.step()
            ep_loss += loss.item()
            n_steps += 1
            pred = logits.argmax(dim=-1)
            correct += (pred == y).sum().item()
        # Val
        with torch.no_grad():
            v_dist = policy.get_distribution(obs_t[val_idx], action_masks=mask_t[val_idx])
            v_logits = v_dist.distribution.logits
            v_pred = v_logits.argmax(dim=-1)
            v_acc = (v_pred == act_t[val_idx]).float().mean().item()
        train_acc = correct / max(1, len(idx))
        elapsed = time.time() - t0
        print(f"  Epoch {ep+1:>2}/{epochs}: loss={ep_loss/max(1,n_steps):.4f} train_acc={train_acc*100:.0f}% val_acc={v_acc*100:.0f}% ({elapsed:.0f}s)", file=sys.stderr, flush=True)

    return model


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--episodes", type=int, default=2000)
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--hidden", type=int, default=192)
    ap.add_argument("--n-layers", type=int, default=3)
    ap.add_argument("--batch", type=int, default=256)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", required=True)
    ap.add_argument("--preset-pool", default="spadaccino,arciere,tank,lanciere,giavellottiere,ascia1h_lanciatore,balestriere",
                    help="Comma-sep preset IDs per mirror 1v1 (default tutti i 7)")
    args = ap.parse_args()

    presets = args.preset_pool.split(",")
    pool = [[p] for p in presets]  # 1v1 mirror per ogni preset
    print(f"=== Imitation V4 ===\n  Preset pool: {len(pool)} (1v1 mirror per archetipo)", file=sys.stderr)
    print(f"  Episodes: {args.episodes}, Epochs: {args.epochs}, Hidden: {args.hidden}", file=sys.stderr)

    print(f"\n=== Step 1: Gather dataset ===", file=sys.stderr)
    obs_arr, act_arr, mask_arr = gather_dataset(args.episodes, pool, args.seed)
    print(f"Gathered {len(obs_arr)} (obs, action, mask) samples", file=sys.stderr)

    # Distribuzione action per sanity
    from collections import Counter
    print(f"Action distribution top-10: {Counter(act_arr.tolist()).most_common(10)}", file=sys.stderr)

    print(f"\n=== Step 2: Train imitation policy ===", file=sys.stderr)
    model = train_imitation(obs_arr, act_arr, mask_arr,
                            hidden=args.hidden, n_layers=args.n_layers,
                            epochs=args.epochs, batch=args.batch, lr=args.lr,
                            seed=args.seed)
    model.save(args.out)
    print(f"\nSaved to {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
