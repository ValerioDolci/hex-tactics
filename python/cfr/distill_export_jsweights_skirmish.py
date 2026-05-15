"""Export student MLP skirmish → TS file con base64 inline.
Variante senza keep_idx (full V3 obs).
"""
import argparse, base64, sys
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn

sys.path.insert(0, '/Users/flaviacasini/claude-bot/sandboxes/valerio/hex-tactics/python')

MAX_ACTIONS = 24

class StudentMLP(nn.Module):
    def __init__(self, in_dim, hidden, n_layers=3):
        super().__init__()
        layers = [nn.Linear(in_dim, hidden), nn.ReLU()]
        for _ in range(n_layers - 1):
            layers += [nn.Linear(hidden, hidden), nn.ReLU()]
        layers.append(nn.Linear(hidden, MAX_ACTIONS))
        self.net = nn.Sequential(*layers)
    def forward(self, x): return self.net(x)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    ckpt = torch.load(args.input, map_location="cpu", weights_only=False)
    in_dim = ckpt["input_dim"]
    hidden = ckpt["hidden"]
    n_layers = ckpt["n_layers"]
    n_params = ckpt["n_params"]

    student = StudentMLP(in_dim, hidden, n_layers)
    student.load_state_dict(ckpt["state_dict"])
    student.eval()

    layers = []
    for m in student.net:
        if isinstance(m, torch.nn.Linear):
            layers.append((m.weight.detach().cpu().numpy().astype(np.float32),
                           m.bias.detach().cpu().numpy().astype(np.float32)))
    sizes = [(w.shape[1], w.shape[0]) for w, _ in layers]

    flat_chunks = []
    for w, b in layers:
        flat_chunks.append(w.flatten()); flat_chunks.append(b)
    flat = np.concatenate(flat_chunks).astype(np.float32)
    raw = flat.tobytes()
    b64 = base64.b64encode(raw).decode("ascii")

    print(f"Layers: {len(layers)}, params: {n_params:,} (~{n_params*4/1024:.1f} KB)", file=sys.stderr)
    print(f"Buffer: {len(raw)} bytes, base64: {len(b64)} chars (~{len(b64)/1024:.0f} KB)", file=sys.stderr)

    out = []
    out.append("// AUTO-GENERATED — DO NOT EDIT BY HAND")
    out.append("// Generato da Sprint 3 Phase 3.D distillation pipeline")
    out.append(f"// Skirmish MLP — distillato da MAPPO trained on curriculum 2v2→4v4")
    out.append(f"// Input: {in_dim} = N_FEATURES_TOTAL_V3 (no build features, NO filtering)")
    out.append(f"// Architettura: {in_dim} → {' → '.join([str(hidden)] * n_layers)} → {MAX_ACTIONS}")
    out.append(f"// Params: {n_params:,} (~{n_params*4/1024:.1f} KB float32, ~{len(b64)/1024:.0f} KB base64)")
    out.append(f"// Performance teacher: 82-90% WR vs basic_ai in skirmish 2v2-4v4")
    out.append(f"// Distillation top1: 93% vs teacher")
    out.append("")
    out.append(f"export const STUDENT_SKIRMISH_INPUT_DIM = {in_dim};")
    out.append(f"export const STUDENT_SKIRMISH_OUTPUT_DIM = {MAX_ACTIONS};")
    out.append("")
    out.append(f"const LAYER_SIZES_SKIRMISH: ReadonlyArray<readonly [number, number]> = [")
    for in_feat, out_feat in sizes:
        out.append(f"  [{in_feat}, {out_feat}],")
    out.append("] as const;")
    out.append("")
    out.append('const WEIGHTS_SKIRMISH_B64 = "' + b64 + '";')
    out.append("")
    out.append("let _weightsSkirmish: Float32Array | null = null;")
    out.append("function getWeightsSkirmish(): Float32Array {")
    out.append("  if (_weightsSkirmish) return _weightsSkirmish;")
    out.append("  const bin = atob(WEIGHTS_SKIRMISH_B64);")
    out.append("  const bytes = new Uint8Array(bin.length);")
    out.append("  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);")
    out.append("  _weightsSkirmish = new Float32Array(bytes.buffer, bytes.byteOffset, bytes.byteLength / 4);")
    out.append("  return _weightsSkirmish;")
    out.append("}")
    out.append("")
    out.append("export function studentMlpSkirmishForward(input: Float32Array | number[]): Float32Array {")
    out.append("  if (input.length !== STUDENT_SKIRMISH_INPUT_DIM) {")
    out.append("    throw new Error(`Input length mismatch: got ${input.length} expected ${STUDENT_SKIRMISH_INPUT_DIM}`);")
    out.append("  }")
    out.append("  const W = getWeightsSkirmish();")
    out.append("  let h: Float32Array = input instanceof Float32Array ? input : new Float32Array(input);")
    out.append("  let offset = 0;")
    out.append("  for (let l = 0; l < LAYER_SIZES_SKIRMISH.length; l++) {")
    out.append("    const [inSize, outSize] = LAYER_SIZES_SKIRMISH[l];")
    out.append("    const wOff = offset;")
    out.append("    const bOff = wOff + inSize * outSize;")
    out.append("    const next = new Float32Array(outSize);")
    out.append("    for (let i = 0; i < outSize; i++) {")
    out.append("      let s = W[bOff + i];")
    out.append("      const rowBase = wOff + i * inSize;")
    out.append("      for (let j = 0; j < inSize; j++) s += h[j] * W[rowBase + j];")
    out.append("      next[i] = l < LAYER_SIZES_SKIRMISH.length - 1 ? Math.max(0, s) : s;")
    out.append("    }")
    out.append("    h = next;")
    out.append("    offset = bOff + outSize;")
    out.append("  }")
    out.append("  return h;")
    out.append("}")
    out.append("")

    Path(args.out).write_text("\n".join(out))
    size_kb = Path(args.out).stat().st_size / 1024
    print(f"Wrote {args.out} ({size_kb:.1f} KB)", file=sys.stderr)


if __name__ == "__main__":
    main()
