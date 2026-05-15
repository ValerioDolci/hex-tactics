"""Eval ottimizzato (CPU, no overhead MPS↔CPU per batch=1)."""
import argparse, json, sys, time
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn

sys.path.insert(0, '/Users/flaviacasini/claude-bot/sandboxes/valerio/hex-tactics/python')
sys.setrecursionlimit(20000)

from cfr.abstract_game import HexTacticsAbstractGame, MAX_ACTIONS, PLAYER_A, PLAYER_B
from cfr.abstraction import BuildSpec, SkillSpec
from cfr.build_features import build_to_features
from hex_tactics.ai.obs_features_v2 import build_obs_v2

DEVICE = torch.device("cpu")  # batch=1 → CPU è più rapido per overhead


class TeacherAdvNet(nn.Module):
    def __init__(self):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(153, 256), nn.ReLU(),
            nn.Linear(256, 256), nn.ReLU(),
            nn.Linear(256, 256), nn.ReLU(),
            nn.Linear(256, MAX_ACTIONS),
        )
    def forward(self, x): return self.net(x)


class StudentVariant(nn.Module):
    def __init__(self, input_dim, hidden, n_layers=3):
        super().__init__()
        layers = [nn.Linear(input_dim, hidden), nn.ReLU()]
        for _ in range(n_layers - 1):
            layers += [nn.Linear(hidden, hidden), nn.ReLU()]
        layers.append(nn.Linear(hidden, MAX_ACTIONS))
        self.net = nn.Sequential(*layers)
    def forward(self, x): return self.net(x)


def reg_to_pol(r, m):
    p = np.maximum(0, r) * m
    s = p.sum()
    return p / s if s > 1e-9 else (m / m.sum() if m.sum() > 0 else m)


def load_build(path: str, name: str) -> BuildSpec:
    d = json.load(open(path))
    sk = tuple(SkillSpec(**s) for s in d.get("skills", []))
    return BuildSpec(weapon=d.get("weapon"), offhand=d.get("offhand"), armor=d.get("armor"),
        skills=sk, name=name, thrown_inventory=tuple(d.get("thrown_inventory", [])),
        backup_weapon=d.get("backup_weapon"), exp_budget=2000)


def play(g, fn0, fn1, n_games, seed_base):
    wins_a = wins_b = 0
    for ep in range(n_games):
        rng = np.random.default_rng(seed_base + ep * 7919)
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
            fn = fn0 if cur == PLAYER_A else fn1
            p = fn(feat, mask, cur)
            a = int(rng.choice(MAX_ACTIONS, p=p))
            st.apply_action(a)
        if st.is_terminal():
            ret = st.returns()
            if ret[0] > 0: wins_a += 1
            elif ret[1] > 0: wins_b += 1
    return (wins_a - wins_b) / n_games


def teacher_fn(nets):
    def fn(feat, mask, cur):
        with torch.no_grad():
            r = nets[cur](torch.from_numpy(feat).unsqueeze(0)).numpy()[0]
        return reg_to_pol(r, mask)
    return fn


def variant_fn(student, keep_idx, bf_a, bf_b):
    keep_arr = np.array(keep_idx, dtype=np.int32)
    bf_a_np = bf_a; bf_b_np = bf_b
    def fn(feat, mask, cur):
        obs_filt = feat[keep_arr]
        bs, bo = (bf_a_np, bf_b_np) if cur == PLAYER_A else (bf_b_np, bf_a_np)
        x = np.concatenate([obs_filt, bs, bo])
        with torch.no_grad():
            logits = student(torch.from_numpy(x).unsqueeze(0)).numpy()[0]
        # Mask + softmax
        logits[mask < 0.5] = -1e9
        e = np.exp(logits - logits.max())
        return e / e.sum()
    return fn


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variants", default="FULL,A,B,C")
    ap.add_argument("--variant-dir", default="/tmp")
    ap.add_argument("--root", default="/Users/flaviacasini/claude-bot/sandboxes/valerio/hex-tactics/python/cfr/nightly_results")
    ap.add_argument("--n", type=int, default=50)
    ap.add_argument("--seed", type=int, default=12345)
    args = ap.parse_args()

    variants = args.variants.split(",")
    students = {}
    for v in variants:
        ckpt_path = Path(args.variant_dir) / f"student_{v}.pt"
        ckpt = torch.load(ckpt_path, map_location='cpu', weights_only=False)
        s = StudentVariant(ckpt["input_dim"], ckpt["hidden"], ckpt["n_layers"])
        s.load_state_dict(ckpt["state_dict"])
        s.eval()
        students[v] = (s, ckpt["keep_idx"], ckpt["n_params"])
        print(f"  Loaded {v}: input={ckpt['input_dim']} hidden={ckpt['hidden']} params={ckpt['n_params']:,}", file=sys.stderr)

    root = Path(args.root)
    skip = {"v2", "lanciere_vs_spa", "spaScudo_vs_arc", "giav_vs_arc"}
    dirs = sorted([d for d in root.iterdir() if d.is_dir() and d.name.startswith("deep_cfr_")])
    dirs = [d for d in dirs if d.name[len("deep_cfr_"):] not in skip]

    results = {v: [] for v in variants}
    results["TT"] = []

    print(f"\nEval su {len(dirs)} matchup, n={args.n} partite/match (CPU)\n", file=sys.stderr)

    n_used = 0
    t_total = time.time()
    for d in dirs:
        meta_path = d / "metadata.json"
        if not meta_path.exists(): continue
        meta = json.load(open(meta_path))
        if "build_a" not in meta or "build_b" not in meta: continue
        try:
            ba = load_build(meta["build_a"], "A")
            bb = load_build(meta["build_b"], "B")
            nets = []
            for p in range(2):
                net = TeacherAdvNet()
                net.load_state_dict(torch.load(d / f"adv_net_p{p}.pt", map_location='cpu'))
                net.eval(); nets.append(net)
        except Exception:
            continue

        bf_a = build_to_features(ba)
        bf_b = build_to_features(bb)
        g = HexTacticsAbstractGame.from_build_specs(ba, bb, seed=args.seed, max_rounds=12)
        g.variable_initial_state = True

        tfn = teacher_fn(nets)
        v_tt = play(g, tfn, tfn, args.n, args.seed)
        results["TT"].append((meta["label"], v_tt))

        line = f"  {meta['label']:30s}  TT={v_tt:+.2f}"
        for v in variants:
            student, keep_idx, _ = students[v]
            sfn = variant_fn(student, keep_idx, bf_a, bf_b)
            v_ss = play(g, sfn, sfn, args.n, args.seed)
            delta = abs(v_ss - v_tt)
            results[v].append((meta["label"], v_ss, delta))
            line += f"  {v}={v_ss:+.2f}(Δ{delta:.2f})"
        print(line, file=sys.stderr, flush=True)
        n_used += 1

    elapsed = time.time() - t_total
    print(f"\n=== Summary ({n_used} matchup, {args.n} partite/match, {elapsed:.0f}s totali) ===", file=sys.stderr)
    print(f"{'Variant':>8} {'avg|Δ|':>10} {'pass(<0.10)':>13} {'marg(<0.20)':>13} {'fail(≥0.20)':>13} {'params':>10}", file=sys.stderr)
    for v in variants:
        deltas = [r[2] for r in results[v]]
        avg = np.mean(deltas)
        n_pass = sum(1 for d in deltas if d < 0.10)
        n_marg = sum(1 for d in deltas if 0.10 <= d < 0.20)
        n_fail = sum(1 for d in deltas if d >= 0.20)
        params = students[v][2]
        print(f"{v:>8} {avg:>10.3f} {n_pass:>13} {n_marg:>13} {n_fail:>13} {params:>10,}", file=sys.stderr)

    out_path = "/tmp/eval_variants_results.json"
    payload = {v: [{"label": l, "v_ss": s, "delta": d} for l,s,d in results[v]] for v in variants}
    payload["TT"] = [{"label": l, "v_tt": s} for l,s in results["TT"]]
    with open(out_path, "w") as f:
        json.dump(payload, f, indent=2)
    print(f"\nResults saved to {out_path}", file=sys.stderr)


if __name__ == "__main__":
    main()
