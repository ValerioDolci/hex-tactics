"""Sprint 2 Variant trainer: distilla student MLP con feature subset.

Usage:
    --variant A: rimuove solo G8 history (indici obs 77-136). 153 → 93 obs feat.
    --variant B: pruning bilanciato (~100 features totali)
    --variant C: aggressivo (~60 features totali)
"""
import argparse, sys, time, json
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn
import torch.optim as optim

DEVICE = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
MAX_ACTIONS = 24

# Layout obs (da obsFeaturesV2.ts/py)
GROUPS = {
    "G1_self": (0, 5), "G2_enemy": (5, 10),
    "G3_equip_self": (10, 31), "G4_equip_enemy": (31, 52),
    "G5_skills": (52, 59), "G6_position": (59, 63),
    "G7_phase_meta": (63, 77), "G8_history": (77, 137),
    "G9_bid": (137, 149), "G10_fase1": (149, 153),
}
BUILD_FEAT_DIM = 39

def get_obs_keep_indices(variant: str):
    """Restituisce gli indici delle obs feature da tenere."""
    if variant == "FULL":
        return list(range(0, 153))
    if variant == "A":
        # Taglia solo G8 history → 153-60 = 93 obs
        keep = list(range(0, 77)) + list(range(137, 153))
    elif variant == "B":
        # Bilanciata: G1+G2 (10) + top 12 G3+G4 + G6 (4) + top 10 G7 + G9 (12) + G10 (4)
        # Top equip: prime indici con peso > 30 (estratti da analisi precedente)
        # Per semplicità prendo indici noti come importanti
        keep = (
            list(range(0, 10)) +                          # G1+G2
            [11, 14, 16] +                                # G3 top (spada_lunga, ascia_1h, lancia_2m)
            [32, 35, 37] +                                # G4 top
            [52] +                                        # G5: solo imp
            list(range(59, 63)) +                         # G6 position
            [63, 64, 65, 70, 71, 72, 73, 76] +            # G7 top phases + atkDice + amAtk
            list(range(137, 149)) +                       # G9 bid (tutto)
            list(range(149, 153))                         # G10 fase1
        )  # = 10+3+3+1+4+8+12+4 = 45 obs
    elif variant == "C":
        # Aggressiva: solo top per gruppo
        keep = (
            list(range(0, 10)) +                          # G1+G2 (10)
            [11, 14] +                                    # G3 top 2
            [32, 35] +                                    # G4 top 2
            list(range(59, 63)) +                         # G6 (4)
            [63, 71, 73, 76] +                            # G7 top 4 (phase + round + atkDice + amAtk)
            [137, 138, 139, 140, 142, 144] +              # G9 top 6
            list(range(149, 153))                         # G10 (4)
        )  # = 10+2+2+4+4+6+4 = 32 obs
    else:
        raise ValueError(f"Unknown variant: {variant}")
    return sorted(set(keep))


class StudentMLP(nn.Module):
    def __init__(self, input_dim: int, hidden: int, n_layers: int = 3, output_dim: int = MAX_ACTIONS):
        super().__init__()
        layers = [nn.Linear(input_dim, hidden), nn.ReLU()]
        for _ in range(n_layers - 1):
            layers += [nn.Linear(hidden, hidden), nn.ReLU()]
        layers.append(nn.Linear(hidden, output_dim))
        self.net = nn.Sequential(*layers)
        self.input_dim = input_dim
        self.hidden = hidden
        self.n_layers = n_layers

    def forward(self, x):
        return self.net(x)


def masked_ce_loss(logits, mask, target):
    masked = logits.masked_fill(mask < 0.5, float("-inf"))
    log_probs = torch.log_softmax(masked, dim=-1)
    log_probs = torch.where(torch.isnan(log_probs) | torch.isinf(log_probs),
                            torch.zeros_like(log_probs), log_probs)
    return -(target * log_probs).sum(dim=-1).mean()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset")
    ap.add_argument("--variant", choices=["FULL", "A", "B", "C"], required=True)
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--batch", type=int, default=512)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--hidden", type=int, default=None, help="default: A=256 B=128 C=64")
    ap.add_argument("--n-layers", type=int, default=3)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    # Hidden defaults per variant
    hidden_defaults = {"FULL": 256, "A": 256, "B": 128, "C": 64}
    hidden = args.hidden or hidden_defaults[args.variant]

    print(f"\n=== Sprint 2 Variant {args.variant} (hidden={hidden}) ===", file=sys.stderr)

    # Carica dataset
    print(f"Loading {args.dataset}...", file=sys.stderr)
    data = np.load(args.dataset, allow_pickle=True)
    obs_full = data["obs"]
    mask = data["mask"]
    policy = data["policy"]
    bs = data["build_self"]
    bo = data["build_opp"]
    n = obs_full.shape[0]
    print(f"  Loaded {n} samples, obs_dim_full={obs_full.shape[1]}", file=sys.stderr)

    # Filtra features
    keep_idx = get_obs_keep_indices(args.variant)
    obs = obs_full[:, keep_idx]
    n_obs = obs.shape[1]
    n_input = n_obs + 2 * BUILD_FEAT_DIM
    print(f"  Variant {args.variant}: keeping {n_obs}/{obs_full.shape[1]} obs features → input_dim={n_input}", file=sys.stderr)

    # Concatenate input
    X = np.concatenate([obs, bs, bo], axis=1).astype(np.float32)
    print(f"  Input X: shape={X.shape}", file=sys.stderr)

    # Train/val split
    rng = np.random.default_rng(0)
    perm = rng.permutation(n)
    n_val = int(n * 0.05)
    val_idx = perm[:n_val]
    train_idx = perm[n_val:]

    X_t = torch.from_numpy(X).to(DEVICE)
    mask_t = torch.from_numpy(mask).to(DEVICE)
    pol_t = torch.from_numpy(policy).to(DEVICE)

    train_X = X_t[train_idx]; train_mask = mask_t[train_idx]; train_pol = pol_t[train_idx]
    val_X = X_t[val_idx]; val_mask = mask_t[val_idx]; val_pol = pol_t[val_idx]

    student = StudentMLP(input_dim=n_input, hidden=hidden, n_layers=args.n_layers).to(DEVICE)
    n_params = sum(p.numel() for p in student.parameters())
    print(f"  Params: {n_params:,}", file=sys.stderr)

    opt = optim.Adam(student.parameters(), lr=args.lr, weight_decay=1e-5)

    n_train = train_X.shape[0]
    best_val = float("inf")
    history = []
    t0 = time.time()
    for ep in range(args.epochs):
        idx = torch.randperm(n_train, device=DEVICE)
        student.train()
        ep_loss, n_b = 0.0, 0
        for i in range(0, n_train, args.batch):
            ii = idx[i:i+args.batch]
            logits = student(train_X[ii])
            loss = masked_ce_loss(logits, train_mask[ii], train_pol[ii])
            opt.zero_grad(); loss.backward()
            torch.nn.utils.clip_grad_norm_(student.parameters(), 1.0)
            opt.step()
            ep_loss += loss.item(); n_b += 1
        train_loss = ep_loss / max(1, n_b)

        student.eval()
        with torch.no_grad():
            v_logits = student(val_X)
            v_loss = masked_ce_loss(v_logits, val_mask, val_pol).item()
            v_pred = v_logits.argmax(dim=-1)
            v_targ = val_pol.argmax(dim=-1)
            v_top1 = (v_pred == v_targ).float().mean().item()
        history.append({"ep": ep, "train_loss": train_loss, "val_loss": v_loss, "val_top1": v_top1})
        if v_loss < best_val:
            best_val = v_loss
            torch.save({
                "state_dict": student.state_dict(),
                "input_dim": n_input,
                "hidden": hidden,
                "n_layers": args.n_layers,
                "variant": args.variant,
                "keep_idx": keep_idx,
                "n_params": n_params,
            }, args.out)
        if ep % 10 == 0 or ep == args.epochs - 1:
            elapsed = time.time() - t0
            print(f"  ep {ep:>3}: train={train_loss:.4f} val={v_loss:.4f} top1={v_top1*100:.1f}%  ({elapsed:.0f}s)", file=sys.stderr)

    elapsed = time.time() - t0
    print(f"\n=== Done in {elapsed:.0f}s. Best val={best_val:.4f}. Saved to {args.out}", file=sys.stderr)
    print(json.dumps({
        "variant": args.variant, "input_dim": n_input, "hidden": hidden, "n_layers": args.n_layers,
        "n_params": n_params, "n_train": n_train, "n_val": n_val,
        "best_val_loss": best_val, "final_val_top1": history[-1]["val_top1"],
        "elapsed_s": elapsed,
    }, indent=2), file=sys.stderr)


if __name__ == "__main__":
    main()
