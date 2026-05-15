"""Decodifica pesi student MLP, calcola feature importance via norma L1 del primo layer."""
import re
import base64
import struct
import sys
from pathlib import Path

WEIGHTS_FILE = "/Users/flaviacasini/claude-bot/sandboxes/valerio/hex-tactics/src/ai/studentMlpWeights.ts"

# Layout features (da obsFeaturesV2.ts e studentMlpWeights.ts header)
GROUPS = [
    ("G1_self_stats",      0,    5),  # hp, slancio, impeto, dadi, weaponLoaded
    ("G2_enemy_stats",     5,   10),  # hp, slancio, impeto, dadi, alive
    ("G3_equip_self",     10,   31),  # weapon(12)+offhand(4)+armor(3)+pad
    ("G4_equip_enemy",    31,   52),
    ("G5_skills_self",    52,   59),  # imp, +1tiro x4, +1dado, +1dadomax
    ("G6_position",       59,   63),  # dist, vis, ≤1, ≤4
    ("G7_phase_meta",     63,   77),  # phase one-hot(8)+round+pa(5)
    ("G8_history",        77,  137),  # 5×12, ZERO-PADDED
    ("G9_bid_context",   137,  149),
    ("G10_fase1",        149,  153),
    ("BUILD_self",       153,  192),  # 39 build features (preset encoding)
    ("BUILD_opp",        192,  231),
]

# Estrai base64 dal file TS
content = Path(WEIGHTS_FILE).read_text()
m = re.search(r'WEIGHTS_B64\s*=\s*"([^"]+)"', content)
if not m:
    print("ERROR: WEIGHTS_B64 non trovato")
    sys.exit(1)
b64 = m.group(1)
print(f"Base64 length: {len(b64)} chars")

raw = base64.b64decode(b64)
print(f"Decoded bytes: {len(raw)}")

# Parsing: i pesi sono float32 little-endian, layer-by-layer
# Layout from header: [231,256], [256,256], [256,256], [256,24]
# Per layer: weights (in*out * 4 bytes) + biases (out * 4 bytes)
LAYER_SIZES = [(231, 256), (256, 256), (256, 256), (256, 24)]
total_floats = sum(i*o + o for i, o in LAYER_SIZES)
print(f"Expected floats: {total_floats}, expected bytes: {total_floats * 4}")

# Verifica match
if len(raw) != total_floats * 4:
    print(f"WARNING: byte count mismatch (got {len(raw)}, expected {total_floats * 4})")
    # Magari c'è BatchNorm o altro
    # Provo a leggere comunque il primo layer

# Leggo solo il primo layer (231 input × 256 hidden)
n_in, n_out = LAYER_SIZES[0]
n_w = n_in * n_out
W = struct.unpack(f"<{n_w}f", raw[:n_w * 4])
print(f"First layer W: {len(W)} floats (expected {n_w})")

# W è layout [in, out] o [out, in]? Tipicamente Linear(in, out) ha weight shape (out, in).
# Provo entrambi e vedo quale dà norme sensate.

import numpy as np
W_arr = np.array(W).reshape(n_out, n_in)  # PyTorch default: (out, in)

# Norma L1 per feature input = somma |W[:, i]| per i in 0..230
importance_l1 = np.abs(W_arr).sum(axis=0)  # shape (231,)
importance_l2 = np.sqrt((W_arr ** 2).sum(axis=0))

print(f"\nImportance L1: min={importance_l1.min():.3f} max={importance_l1.max():.3f} mean={importance_l1.mean():.3f}")

# Ranking per gruppo
print("\n=== Importance L1 per gruppo (somma + media + count) ===")
print(f"{'Group':<22} {'count':>6} {'sum_L1':>10} {'mean_L1':>10} {'max_L1':>10} {'rank_top':>10}")
group_stats = []
for name, start, end in GROUPS:
    sub = importance_l1[start:end]
    group_stats.append((name, end-start, sub.sum(), sub.mean(), sub.max(), start, end))
    print(f"{name:<22} {end-start:>6} {sub.sum():>10.2f} {sub.mean():>10.3f} {sub.max():>10.3f}")

# Top 30 features
print("\n=== Top 30 features (importance L1) ===")
order = np.argsort(-importance_l1)
def feat_to_group(idx):
    for name, start, end in GROUPS:
        if start <= idx < end:
            return f"{name}[{idx-start}]"
    return "?"

for rank, idx in enumerate(order[:30], 1):
    print(f"  {rank:>3}. feat[{idx:>3}] {feat_to_group(idx):<25} L1={importance_l1[idx]:.3f}")

# Bottom 30 features (per vedere le inutili)
print("\n=== Bottom 30 features (importance L1) ===")
for rank, idx in enumerate(order[-30:], 1):
    print(f"  {rank:>3}. feat[{idx:>3}] {feat_to_group(idx):<25} L1={importance_l1[idx]:.3f}")

# Quante feature contribuiscono a 80% della massa?
sorted_imp = np.sort(importance_l1)[::-1]
cum = np.cumsum(sorted_imp) / sorted_imp.sum()
n_80 = np.searchsorted(cum, 0.80) + 1
n_90 = np.searchsorted(cum, 0.90) + 1
print(f"\nCovered 80% importance: top {n_80}/231 features ({n_80/231*100:.0f}%)")
print(f"Covered 90% importance: top {n_90}/231 features ({n_90/231*100:.0f}%)")
