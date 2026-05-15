"""Fine-tuning del modello C via self-play REINFORCE.

Pipeline:
1. Carica C distillato
2. Loop N cicli:
   a. Self-play su tutti i matchup (k partite ciascuno) — campiona azioni
   b. Calcola return-to-go per ogni step (winner-based)
   c. Update via REINFORCE policy gradient con baseline
3. Salva C_finetuned.pt

Loss: -log P(action | state) * advantage
advantage = return - baseline (= media return per giocatore)
"""
import argparse, json, sys, time
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn
import torch.optim as optim
import torch.distributions as D

sys.path.insert(0, '/Users/flaviacasini/claude-bot/sandboxes/valerio/hex-tactics/python')
sys.setrecursionlimit(20000)

from cfr.abstract_game import HexTacticsAbstractGame, MAX_ACTIONS, PLAYER_A, PLAYER_B
from cfr.abstraction import BuildSpec, SkillSpec
from cfr.build_features import build_to_features
from hex_tactics.ai.obs_features_v2 import build_obs_v2

DEVICE = torch.device("cpu")  # rapido per inference batch=1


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


def selfplay_episode(g, model, keep_arr, bf_a, bf_b, rng):
    """Gioca una partita con sampling stocastico, restituisce trajectories per A e B."""
    traj_a, traj_b = [], []  # list of (x, action_idx, mask, player)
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
        e = np.exp(logits - logits.max())
        p = e / e.sum()
        a = int(rng.choice(MAX_ACTIONS, p=p))
        # salva (x, a, mask) prima di apply
        if cur == PLAYER_A:
            traj_a.append((x, a, mask))
        else:
            traj_b.append((x, a, mask))
        st.apply_action(a)
    # Outcome
    ret_a, ret_b = 0.0, 0.0
    if st.is_terminal():
        r = st.returns()
        ret_a, ret_b = float(r[0]), float(r[1])
    return traj_a, traj_b, ret_a, ret_b


def reinforce_update(model, model_init, optimizer, batch, baseline=0.0,
                      kl_coef=0.5, entropy_coef=0.05):
    """REINFORCE + KL penalty verso policy iniziale (anti-mode-collapse).
    Loss: -log P(a|x)*(R-b) + kl_coef * KL(P_init||P) - entropy_coef * H(P)
    """
    if not batch: return 0.0, 0.0, 0.0
    xs = torch.from_numpy(np.stack([b[0] for b in batch])).float()
    actions = torch.tensor([b[1] for b in batch], dtype=torch.long)
    masks = torch.from_numpy(np.stack([b[2] for b in batch])).float()
    returns = torch.tensor([b[3] for b in batch], dtype=torch.float32)
    # Normalizza advantages per stabilità (z-score)
    advantages = returns - baseline
    if advantages.std() > 1e-6:
        advantages = advantages / (advantages.std() + 1e-6)

    logits = model(xs)
    logits = logits.masked_fill(masks < 0.5, -1e9)
    log_probs = torch.log_softmax(logits, dim=-1)
    chosen_log_probs = log_probs.gather(1, actions.unsqueeze(1)).squeeze(1)
    pg_loss = -(chosen_log_probs * advantages).mean()

    # KL penalty vs policy iniziale
    with torch.no_grad():
        logits_init = model_init(xs).masked_fill(masks < 0.5, -1e9)
        probs_init = torch.softmax(logits_init, dim=-1)
        log_probs_init = torch.log_softmax(logits_init, dim=-1)
    kl = (probs_init * (log_probs_init - log_probs)).sum(dim=-1)
    kl = torch.where(torch.isnan(kl) | torch.isinf(kl), torch.zeros_like(kl), kl)
    kl_loss = kl.mean()

    probs = torch.softmax(logits, dim=-1)
    entropy = -(probs * torch.log(probs.clamp(min=1e-9))).sum(dim=-1).mean()

    total_loss = pg_loss + kl_coef * kl_loss - entropy_coef * entropy

    optimizer.zero_grad()
    total_loss.backward()
    torch.nn.utils.clip_grad_norm_(model.parameters(), 0.5)
    optimizer.step()
    return pg_loss.item(), kl_loss.item(), entropy.item()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/tmp/student_C.pt")
    ap.add_argument("--output", default="/tmp/student_C_finetuned.pt")
    ap.add_argument("--cycles", type=int, default=5)
    ap.add_argument("--games-per-matchup", type=int, default=20)
    ap.add_argument("--epochs-per-cycle", type=int, default=3)
    ap.add_argument("--lr", type=float, default=1e-4)  # più basso per fine-tuning
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--root", default="/Users/flaviacasini/claude-bot/sandboxes/valerio/hex-tactics/python/cfr/nightly_results")
    args = ap.parse_args()

    print(f"Loading {args.input}", file=sys.stderr)
    ckpt = torch.load(args.input, map_location='cpu', weights_only=False)
    model = StudentVariant(ckpt["input_dim"], ckpt["hidden"], ckpt["n_layers"])
    model.load_state_dict(ckpt["state_dict"])
    keep_arr = np.array(ckpt["keep_idx"], dtype=np.int32)
    print(f"  C: input={ckpt['input_dim']} hidden={ckpt['hidden']} params={ckpt['n_params']:,}", file=sys.stderr)

    # Gather matchup builds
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
        bf_a = build_to_features(ba)
        bf_b = build_to_features(bb)
        matchups.append((meta["label"], ba, bb, bf_a, bf_b))
    print(f"Self-play su {len(matchups)} matchup, {args.games_per_matchup} partite/cycle\n", file=sys.stderr)

    # Salva una COPIA del modello iniziale come reference per KL penalty
    model_init = StudentVariant(ckpt["input_dim"], ckpt["hidden"], ckpt["n_layers"])
    model_init.load_state_dict(ckpt["state_dict"])
    model_init.eval()
    for p in model_init.parameters():
        p.requires_grad = False

    optimizer = optim.Adam(model.parameters(), lr=args.lr, weight_decay=1e-5)
    seed_offset = 100000

    for cycle in range(args.cycles):
        t_cycle = time.time()
        # 1. Self-play (collect transitions con return = outcome del giocatore)
        all_transitions = []  # (x, action, mask, return)
        wins_a_total = wins_b_total = 0
        for label, ba, bb, bf_a, bf_b in matchups:
            g = HexTacticsAbstractGame.from_build_specs(ba, bb, seed=args.seed + cycle * 1000, max_rounds=12)
            g.variable_initial_state = True
            for ep in range(args.games_per_matchup):
                rng = np.random.default_rng(seed_offset + cycle * 100000 + ep * 7919)
                ta, tb, ra, rb = selfplay_episode(g, model, keep_arr, bf_a, bf_b, rng)
                if ra > 0: wins_a_total += 1
                elif rb > 0: wins_b_total += 1
                # Aggiungi al batch con il proprio return
                for x, a, m in ta:
                    all_transitions.append((x, a, m, ra))
                for x, a, m in tb:
                    all_transitions.append((x, a, m, rb))

        n_trans = len(all_transitions)
        # 2. REINFORCE update con baseline (media return globale)
        baseline = float(np.mean([t[3] for t in all_transitions])) if all_transitions else 0.0
        # Multiple epochs sui dati raccolti
        rng_shuf = np.random.default_rng(seed_offset + cycle)
        ep_pg, ep_kl, ep_ent = 0.0, 0.0, 0.0
        n_steps = 0
        for ep in range(args.epochs_per_cycle):
            idx = rng_shuf.permutation(n_trans)
            BATCH = 256
            for i in range(0, n_trans, BATCH):
                batch = [all_transitions[j] for j in idx[i:i+BATCH]]
                pg, kl, ent = reinforce_update(model, model_init, optimizer, batch, baseline=baseline)
                ep_pg += pg; ep_kl += kl; ep_ent += ent; n_steps += 1
        avg_pg = ep_pg / max(1, n_steps)
        avg_kl = ep_kl / max(1, n_steps)
        avg_ent = ep_ent / max(1, n_steps)

        elapsed = time.time() - t_cycle
        print(f"Cycle {cycle+1}/{args.cycles}: {n_trans} trans, win_A={wins_a_total} win_B={wins_b_total} (b={baseline:+.3f}), pg_loss={avg_pg:.4f} kl={avg_kl:.4f} ent={avg_ent:.3f}  ({elapsed:.0f}s)", file=sys.stderr)

    # Save
    torch.save({
        "state_dict": model.state_dict(),
        "input_dim": ckpt["input_dim"],
        "hidden": ckpt["hidden"],
        "n_layers": ckpt["n_layers"],
        "variant": ckpt.get("variant", "C") + "_finetuned",
        "keep_idx": ckpt["keep_idx"],
        "n_params": ckpt["n_params"],
    }, args.output)
    print(f"\nSaved fine-tuned model to {args.output}", file=sys.stderr)


if __name__ == "__main__":
    main()
