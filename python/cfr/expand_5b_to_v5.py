"""Espande pesi Stage 5b (V3, 118 features input) → V5 (158 features input).

Tecnica: il primo layer del modello è Linear(118 → hidden). Espando a
Linear(158 → hidden) copiando le prime 118 colonne dei pesi 5b e zero-init
delle 40 colonne nuove. Bias e tutti i layer successivi (mlp_extractor,
value_net, action_net) rimangono identici.

Effetto: il modello con V5 input parte producendo le STESSE azioni del 5b
(perché le 40 nuove features sono moltiplicate per 0 e non contribuiscono).
RL refining poi impara gradualmente a usare le nuove dims.

Usage:
    python -m cfr.expand_5b_to_v5
"""
import sys, os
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
from hex_tactics_env.skirmish_env import SkirmishEnv


OLD_PATH = '/tmp/skirmish_stage5b_master.zip'
NEW_PATH = '/tmp/skirmish_5b_expanded_v5.zip'
OLD_INPUT = 118  # V3
NEW_INPUT = 158  # V5


def mask_fn(env):
    return env.action_masks()


def main():
    print(f"Loading Stage 5b (V3, {OLD_INPUT} input features)...", flush=True)
    old_model = MaskablePPO.load(OLD_PATH)
    old_policy = old_model.policy

    # Verifica input layer shape
    # MaskableActorCriticPolicy ha mlp_extractor con policy_net e value_net
    # primo layer: mlp_extractor.policy_net[0].weight = [hidden, input_dim]
    pe = old_policy.mlp_extractor
    print(f"old policy_net structure: {pe.policy_net}", flush=True)
    print(f"old value_net structure: {pe.value_net}", flush=True)
    old_pi_w0 = pe.policy_net[0].weight.detach().clone()
    old_pi_b0 = pe.policy_net[0].bias.detach().clone()
    old_vf_w0 = pe.value_net[0].weight.detach().clone()
    old_vf_b0 = pe.value_net[0].bias.detach().clone()
    hidden = old_pi_w0.shape[0]
    in_dim_actual = old_pi_w0.shape[1]
    print(f"old first layer: in={in_dim_actual}, hidden={hidden}", flush=True)
    assert in_dim_actual == OLD_INPUT, f"Expected {OLD_INPUT}, got {in_dim_actual}"

    # ────────────────────────────────────────
    # Crea NEW model con stessa arch ma input V5
    # ────────────────────────────────────────
    print(f"\nCreating new model with input {NEW_INPUT}...", flush=True)
    def _make():
        return ActionMasker(SkirmishEnv(team_size=2, opponent_kind='basic_ai',
                                        max_steps=300, seed=42,
                                        team_size_pool=[1, 2, 3, 4]), mask_fn)
    venv = DummyVecEnv([_make])
    # Stessi hyperparams del 5b
    policy_kwargs = dict(net_arch=dict(pi=[hidden] * 3, vf=[hidden] * 3))
    new_model = MaskablePPO(
        MaskableActorCriticPolicy, venv,
        learning_rate=1e-4, n_steps=2048, batch_size=256, n_epochs=10,
        gamma=0.99, gae_lambda=0.95, clip_range=0.2, ent_coef=0.01,
        verbose=0, seed=42, policy_kwargs=policy_kwargs, device='cpu',
    )
    new_policy = new_model.policy
    new_pe = new_policy.mlp_extractor
    print(f"new policy_net structure: {new_pe.policy_net}", flush=True)
    assert new_pe.policy_net[0].weight.shape == (hidden, NEW_INPUT), \
        f"new shape mismatch: {new_pe.policy_net[0].weight.shape}"

    # ────────────────────────────────────────
    # Copia pesi: primi 118 colonne = 5b weights, altre 40 = zero
    # ────────────────────────────────────────
    with torch.no_grad():
        # Policy net first layer
        new_w = torch.zeros(hidden, NEW_INPUT, dtype=old_pi_w0.dtype)
        new_w[:, :OLD_INPUT] = old_pi_w0
        new_pe.policy_net[0].weight.copy_(new_w)
        new_pe.policy_net[0].bias.copy_(old_pi_b0)

        # Value net first layer (uguale)
        new_vw = torch.zeros(hidden, NEW_INPUT, dtype=old_vf_w0.dtype)
        new_vw[:, :OLD_INPUT] = old_vf_w0
        new_pe.value_net[0].weight.copy_(new_vw)
        new_pe.value_net[0].bias.copy_(old_vf_b0)

        # Copia tutti i layers successivi della policy + value + action_net
        # Iter dei layers di policy_net (skip first che ho già fatto)
        for i in range(1, len(pe.policy_net)):
            if hasattr(pe.policy_net[i], 'weight'):
                new_pe.policy_net[i].weight.copy_(pe.policy_net[i].weight.detach())
                new_pe.policy_net[i].bias.copy_(pe.policy_net[i].bias.detach())
        for i in range(1, len(pe.value_net)):
            if hasattr(pe.value_net[i], 'weight'):
                new_pe.value_net[i].weight.copy_(pe.value_net[i].weight.detach())
                new_pe.value_net[i].bias.copy_(pe.value_net[i].bias.detach())

        # action_net (output layer policy)
        new_policy.action_net.weight.copy_(old_policy.action_net.weight.detach())
        new_policy.action_net.bias.copy_(old_policy.action_net.bias.detach())
        # value_net (output layer value)
        new_policy.value_net.weight.copy_(old_policy.value_net.weight.detach())
        new_policy.value_net.bias.copy_(old_policy.value_net.bias.detach())

    print("\nWeights copied (V3 dims) + zero-init (V5 extras). Saving...", flush=True)
    new_model.save(NEW_PATH)
    print(f"Saved {NEW_PATH}", flush=True)

    # ────────────────────────────────────────
    # Verifica sanity: con extra=0 deve produrre stesse logits del 5b su sample
    # ────────────────────────────────────────
    print("\n=== Sanity check: V5 con extras=0 vs 5b stesso obs V3 ===")
    # Genera 1 obs V5 da un env e azzera le extras
    test_env = SkirmishEnv(team_size=1, opponent_kind='basic_ai', max_steps=100, seed=7,
                          preset_pool=[['spadaccino'], ['spadaccino']])
    obs_v5, info = test_env.reset()
    obs_v3 = obs_v5[:OLD_INPUT].copy()
    mask = test_env.action_masks().astype(np.float32)

    with torch.no_grad():
        # New model with full V5 obs (extras attive)
        ot_v5 = torch.from_numpy(obs_v5).float().unsqueeze(0)
        mt = torch.from_numpy(mask).unsqueeze(0)
        new_dist = new_policy.get_distribution(ot_v5, action_masks=mt)
        new_logits = new_dist.distribution.logits.numpy()[0]

        # New model with V5 obs MA extras=0 (per verificare invarianza vs 5b)
        obs_v5_zero = obs_v5.copy(); obs_v5_zero[OLD_INPUT:] = 0
        ot_v5z = torch.from_numpy(obs_v5_zero).float().unsqueeze(0)
        new_dist_z = new_policy.get_distribution(ot_v5z, action_masks=mt)
        new_logits_z = new_dist_z.distribution.logits.numpy()[0]

        # Old model with V3 obs (NB: old_model env è V3, ma per inference accetta obs_v3 dim 118)
        # Per fare sanity, valuto direttamente policy V3 con obs V3
        ot_v3 = torch.from_numpy(obs_v3).float().unsqueeze(0)
        old_dist = old_policy.get_distribution(ot_v3, action_masks=mt)
        old_logits = old_dist.distribution.logits.numpy()[0]

    print(f"  5b logits (top 5): {old_logits[:5].round(3)}")
    print(f"  V5 zeroed (top 5): {new_logits_z[:5].round(3)}")
    print(f"  V5 full obs (top5): {new_logits[:5].round(3)}")
    print(f"  Argmax 5b: {old_logits.argmax()}, V5 zeroed: {new_logits_z.argmax()}, V5 full: {new_logits.argmax()}")
    print(f"  Match 5b == V5_zeroed argmax: {old_logits.argmax() == new_logits_z.argmax()}")


if __name__ == "__main__":
    main()
