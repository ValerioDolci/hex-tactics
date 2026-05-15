"""Iterated Distillation: C gioca self-play, le mosse del vincente diventano
target supervised per ridistillare. Più stabile di REINFORCE puro perché
loss = cross-entropy con target hard (one-hot sull'azione effettivamente
scelta dal vincente) — niente reward propagation, niente mode collapse.

Pipeline per ogni cycle:
1. Self-play del modello attuale su tutti i matchup
2. Tieni solo le mosse delle partite VINTE (scarta tie/timeout)
3. Loss = CE(model(x), action_chosen_by_winner) + kl_coef * KL(P || P_init)
4. Update modello, iterazione successiva
"""
import argparse, json, sys, time
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn
import torch.optim as optim

sys.path.insert(0, '/Users/flaviacasini/claude-bot/sandboxes/valerio/hex-tactics/python')
sys.setrecursionlimit(20000)

from cfr.abstract_game import HexTacticsAbstractGame, MAX_ACTIONS, PLAYER_A, PLAYER_B
from cfr.abstraction import BuildSpec, SkillSpec
from cfr.build_features import build_to_features
from hex_tactics.ai.obs_features_v2 import build_obs_v2

DEVICE = torch.device("cpu")


class StudentVariant(nn.Module):
    def __init__(self, input_dim, hidden, n_layers=3):
        super().__init__()
        layers = [nn.Linear(input_dim, hidden), nn.ReLU()]
        for _ in range(n_layers - 1):
            layers += [nn.Linear(hidden, hidden), nn.ReLU()]
        layers.append(nn.Linear(hidden, MAX_ACTIONS))
        self.net = nn.Sequential(*layers)
    def forward(self, x): return self.net(x)


def load_build(path: str, name: str) -> BuildSpec:
    d = json.load(open(path))
    sk = tuple(SkillSpec(**s) for s in d.get("skills", []))
    return BuildSpec(weapon=d.get("weapon"), offhand=d.get("offhand"), armor=d.get("armor"),
        skills=sk, name=name, thrown_inventory=tuple(d.get("thrown_inventory", [])),
        backup_weapon=d.get("backup_weapon"), exp_budget=2000)


def selfplay_episode(g, model, keep_arr, bf_a, bf_b, rng, temperature=1.0):
    """Self-play con sampling temperaturato. Restituisce trajectory + outcome."""
    traj_a, traj_b = [], []
    st = g.new_initial_state()
    while not st.is_terminal():
        cur = st.current_player()
        if cur < 0:
            l = st.legal_actions()
            if not l: break
            st.apply_action(l[0]); continue
        legal = st.legal_actions()
        cfr = st._cfr_state
        gs = cfr.game_state
        fa = "A" if cur == PLAYER_A else "B"
        feat = np.array(build_obs_v2(gs, agent_faction=fa, history_self=[], history_enemy=[],
                                      enforce_simultaneous_privacy=False), dtype=np.float32)
        mask = np.zeros(MAX_ACTIONS, dtype=np.float32)
        for a in legal: mask[a] = 1
        obs_filt = feat[keep_arr]
        bs, bo = (bf_a, bf_b) if cur == PLAYER_A else (bf_b, bf_a)
        x = np.concatenate([obs_filt, bs, bo]).astype(np.float32)
        with torch.no_grad():
            logits = model(torch.from_numpy(x).unsqueeze(0)).numpy()[0]
        logits[mask < 0.5] = -1e9
        # Apply temperature
        logits_t = logits / max(0.01, temperature)
        e = np.exp(logits_t - logits_t.max())
        p = e / e.sum()
        a = int(rng.choice(MAX_ACTIONS, p=p))
        if cur == PLAYER_A:
            traj_a.append((x, a, mask))
        else:
            traj_b.append((x, a, mask))
        st.apply_action(a)
    ret_a, ret_b = 0.0, 0.0
    if st.is_terminal():
        r = st.returns()
        ret_a, ret_b = float(r[0]), float(r[1])
    return traj_a, traj_b, ret_a, ret_b


def distill_update(model, model_init, optimizer, batch, kl_coef=0.3):
    """Supervised CE loss + KL penalty vs init."""
    if not batch: return 0.0, 0.0
    xs = torch.from_numpy(np.stack([b[0] for b in batch])).float()
    actions = torch.tensor([b[1] for b in batch], dtype=torch.long)
    masks = torch.from_numpy(np.stack([b[2] for b in batch])).float()

    logits = model(xs)
    logits_masked = logits.masked_fill(masks < 0.5, -1e9)
    log_probs = torch.log_softmax(logits_masked, dim=-1)
    # Cross-entropy: -log P(action)
    ce_loss = -log_probs.gather(1, actions.unsqueeze(1)).squeeze(1).mean()

    # KL vs init (anti-collapse + anti-overfit)
    with torch.no_grad():
        logits_init = model_init(xs).masked_fill(masks < 0.5, -1e9)
        probs_init = torch.softmax(logits_init, dim=-1)
        log_probs_init = torch.log_softmax(logits_init, dim=-1)
    kl = (probs_init * (log_probs_init - log_probs)).sum(dim=-1)
    kl = torch.where(torch.isnan(kl) | torch.isinf(kl), torch.zeros_like(kl), kl)
    kl_loss = kl.mean()

    total = ce_loss + kl_coef * kl_loss

    optimizer.zero_grad()
    total.backward()
    torch.nn.utils.clip_grad_norm_(model.parameters(), 0.5)
    optimizer.step()
    return ce_loss.item(), kl_loss.item()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/tmp/student_C.pt")
    ap.add_argument("--output", default="/tmp/student_C_id.pt")
    ap.add_argument("--cycles", type=int, default=10)
    ap.add_argument("--games-per-matchup", type=int, default=20)
    ap.add_argument("--epochs-per-cycle", type=int, default=5)
    ap.add_argument("--lr", type=float, default=5e-5)
    ap.add_argument("--kl-coef", type=float, default=0.3)
    ap.add_argument("--temperature", type=float, default=1.0)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--root", default="/Users/flaviacasini/claude-bot/sandboxes/valerio/hex-tactics/python/cfr/nightly_results")
    args = ap.parse_args()

    print(f"Loading {args.input}", file=sys.stderr)
    ckpt = torch.load(args.input, map_location='cpu', weights_only=False)
    model = StudentVariant(ckpt["input_dim"], ckpt["hidden"], ckpt["n_layers"])
    model.load_state_dict(ckpt["state_dict"])
    keep_arr = np.array(ckpt["keep_idx"], dtype=np.int32)
    print(f"  C: input={ckpt['input_dim']} hidden={ckpt['hidden']} params={ckpt['n_params']:,}", file=sys.stderr)

    # Salva init reference (frozen)
    model_init = StudentVariant(ckpt["input_dim"], ckpt["hidden"], ckpt["n_layers"])
    model_init.load_state_dict(ckpt["state_dict"])
    model_init.eval()
    for p in model_init.parameters():
        p.requires_grad = False

    # Matchups
    root = Path(args.root)
    skip = {"v2", "lanciere_vs_spa", "spaScudo_vs_arc", "giav_vs_arc"}
    dirs = sorted([d for d in root.iterdir() if d.is_dir() and d.name.startswith("deep_cfr_")])
    dirs = [d for d in dirs if d.name[len("deep_cfr_"):] not in skip]

    matchups = []
    for d in dirs:
        meta_path = d / "metadata.json"
        if not meta_path.exists(): continue
        meta = json.load(open(meta_path))
        if "build_a" not in meta or "build_b" not in meta: continue
        try:
            ba = load_build(meta["build_a"], "A")
            bb = load_build(meta["build_b"], "B")
        except Exception:
            continue
        matchups.append((meta["label"], ba, bb, build_to_features(ba), build_to_features(bb)))
    print(f"Iterated distill su {len(matchups)} matchup × {args.games_per_matchup} games × {args.cycles} cycles\n", file=sys.stderr)

    optimizer = optim.Adam(model.parameters(), lr=args.lr, weight_decay=1e-5)
    seed_off = 200000

    best_ratio = 0.0
    for cycle in range(args.cycles):
        t0 = time.time()
        # 1. Self-play, tieni solo trajectory del vincente
        winner_data = []  # (x, action, mask)
        n_a_wins = n_b_wins = n_draws = 0
        for label, ba, bb, bf_a, bf_b in matchups:
            g = HexTacticsAbstractGame.from_build_specs(ba, bb, seed=args.seed + cycle * 1000, max_rounds=12)
            g.variable_initial_state = True
            for ep in range(args.games_per_matchup):
                rng = np.random.default_rng(seed_off + cycle * 100000 + ep * 7919)
                ta, tb, ra, rb = selfplay_episode(g, model, keep_arr, bf_a, bf_b, rng, temperature=args.temperature)
                if ra > 0:
                    n_a_wins += 1
                    for x, a, m in ta: winner_data.append((x, a, m))
                elif rb > 0:
                    n_b_wins += 1
                    for x, a, m in tb: winner_data.append((x, a, m))
                else:
                    n_draws += 1

        n_total = n_a_wins + n_b_wins + n_draws
        ratio = (n_a_wins + n_b_wins) / max(1, n_total)
        n_data = len(winner_data)

        # 2. Supervised distill on winner trajectories
        rng_shuf = np.random.default_rng(seed_off + cycle)
        ce_sum, kl_sum, n_steps = 0.0, 0.0, 0
        for ep in range(args.epochs_per_cycle):
            idx = rng_shuf.permutation(n_data)
            BATCH = 256
            for i in range(0, n_data, BATCH):
                batch = [winner_data[j] for j in idx[i:i+BATCH]]
                ce, kl = distill_update(model, model_init, optimizer, batch, kl_coef=args.kl_coef)
                ce_sum += ce; kl_sum += kl; n_steps += 1

        avg_ce = ce_sum / max(1, n_steps)
        avg_kl = kl_sum / max(1, n_steps)
        elapsed = time.time() - t0
        print(f"Cycle {cycle+1}/{args.cycles}: {n_total} games (A={n_a_wins} B={n_b_wins} draw={n_draws}, ratio_decisive={ratio:.0%}), {n_data} winner-states, ce={avg_ce:.4f} kl={avg_kl:.4f}  ({elapsed:.0f}s)", file=sys.stderr)

    torch.save({
        "state_dict": model.state_dict(),
        "input_dim": ckpt["input_dim"],
        "hidden": ckpt["hidden"],
        "n_layers": ckpt["n_layers"],
        "variant": ckpt.get("variant", "C") + "_iterated",
        "keep_idx": ckpt["keep_idx"],
        "n_params": ckpt["n_params"],
    }, args.output)
    print(f"\nSaved iterated-distilled model to {args.output}", file=sys.stderr)


if __name__ == "__main__":
    main()
