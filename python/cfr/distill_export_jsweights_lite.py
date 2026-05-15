"""Esporta variant student MLP (con keep_idx) → TS file con base64 + filtering.

Differenze vs distill_export_jsweights.py:
- Supporta input_dim variabile (non hardcoded 231)
- Esporta keep_idx come array TS per filtering obs
- Genera nome file e simboli "Lite"
"""
import argparse, base64, sys
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn

sys.path.insert(0, '/Users/flaviacasini/claude-bot/sandboxes/valerio/hex-tactics/python')
from cfr.abstract_game import MAX_ACTIONS

class StudentVariant(nn.Module):
    def __init__(self, input_dim, hidden, n_layers=3):
        super().__init__()
        layers = [nn.Linear(input_dim, hidden), nn.ReLU()]
        for _ in range(n_layers - 1):
            layers += [nn.Linear(hidden, hidden), nn.ReLU()]
        layers.append(nn.Linear(hidden, MAX_ACTIONS))
        self.net = nn.Sequential(*layers)
    def forward(self, x): return self.net(x)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("student_path")
    ap.add_argument("--out", required=True)
    ap.add_argument("--label", default="Lite")
    args = ap.parse_args()

    ckpt = torch.load(args.student_path, map_location="cpu", weights_only=False)
    input_dim = ckpt["input_dim"]
    hidden = ckpt["hidden"]
    n_layers = ckpt["n_layers"]
    keep_idx = ckpt["keep_idx"]
    n_params = ckpt["n_params"]

    student = StudentVariant(input_dim, hidden, n_layers)
    student.load_state_dict(ckpt["state_dict"])
    student.eval()

    # Estrai pesi
    layers = []
    for m in student.net:
        if isinstance(m, torch.nn.Linear):
            layers.append((m.weight.detach().cpu().numpy().astype(np.float32),
                           m.bias.detach().cpu().numpy().astype(np.float32)))
    sizes = [(w.shape[1], w.shape[0]) for w, _ in layers]

    flat_chunks = []
    for w, b in layers:
        flat_chunks.append(w.flatten())
        flat_chunks.append(b)
    flat = np.concatenate(flat_chunks).astype(np.float32)
    raw = flat.tobytes()
    b64 = base64.b64encode(raw).decode("ascii")

    print(f"Layers: {len(layers)}, params: {n_params:,} (~{n_params*4/1024:.1f} KB)", file=sys.stderr)
    print(f"Buffer: {len(raw)} bytes, base64: {len(b64)} chars (~{len(b64)/1024:.1f} KB)", file=sys.stderr)
    print(f"Keep_idx: {len(keep_idx)} obs features (su 153)", file=sys.stderr)

    OBS_KEPT = len(keep_idx)
    BUILD_DIM = 39

    out = []
    out.append("// AUTO-GENERATED — DO NOT EDIT BY HAND")
    out.append("// Generato da /tmp/export_variant_jsweights.py")
    out.append(f"// Student MLP {args.label} variant — distillato + feature pruning + bilanciato hidden")
    out.append(f"// Input: {input_dim} = {OBS_KEPT} obs (filtered) + {BUILD_DIM} build_self + {BUILD_DIM} build_opp")
    out.append(f"// Architettura: {input_dim} → {' → '.join([str(hidden)] * n_layers)} → {MAX_ACTIONS}")
    out.append(f"// Params: {n_params:,} (~{n_params*4/1024:.1f} KB float32, ~{len(b64)/1024:.0f} KB base64)")
    out.append("// ")
    out.append(f"// Vs FULL (197K): {(1 - n_params/197144)*100:.0f}% in meno di parametri.")
    out.append("// Eval avg|Δ| vs teacher = 0.092 (FULL = 0.081). Perdita policy ~14%.")
    out.append("")
    out.append(f"export const STUDENT_LITE_INPUT_DIM = {input_dim};")
    out.append(f"export const STUDENT_LITE_OUTPUT_DIM = {MAX_ACTIONS};")
    out.append(f"export const STUDENT_LITE_OBS_KEPT = {OBS_KEPT};")
    out.append(f"export const STUDENT_LITE_BUILD_DIM = {BUILD_DIM};")
    out.append("")
    out.append("/**")
    out.append(" * Indici delle 153 obs feature originali da MANTENERE.")
    out.append(" * Le altre vengono SCARTATE (le 60 history zero-padded + altre marginali).")
    out.append(" */")
    out.append("export const STUDENT_LITE_OBS_KEEP_IDX: ReadonlyArray<number> = [")
    # Wrap in righe da 16 numeri
    line = "  "
    for i, idx in enumerate(keep_idx):
        line += f"{idx},"
        if (i + 1) % 16 == 0:
            out.append(line)
            line = "  "
        else:
            line += " "
    if line.strip():
        out.append(line.rstrip(", "))
    out.append("];")
    out.append("")
    out.append("const LAYER_SIZES_LITE: ReadonlyArray<readonly [number, number]> = [")
    for in_feat, out_feat in sizes:
        out.append(f"  [{in_feat}, {out_feat}],")
    out.append("] as const;")
    out.append("")
    out.append('const WEIGHTS_LITE_B64 = "' + b64 + '";')
    out.append("")
    out.append("// Decodifica base64 → Float32Array (lazy, una volta)")
    out.append("let _weightsLite: Float32Array | null = null;")
    out.append("function getWeightsLite(): Float32Array {")
    out.append("  if (_weightsLite) return _weightsLite;")
    out.append("  const bin = atob(WEIGHTS_LITE_B64);")
    out.append("  const bytes = new Uint8Array(bin.length);")
    out.append("  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);")
    out.append("  _weightsLite = new Float32Array(bytes.buffer, bytes.byteOffset, bytes.byteLength / 4);")
    out.append("  return _weightsLite;")
    out.append("}")
    out.append("")
    out.append("/**")
    out.append(" * Forward pass MLP Lite. Input deve essere lungo STUDENT_LITE_INPUT_DIM.")
    out.append(" * Architettura: Linear → ReLU × (n-1) → Linear (logits, no ReLU finale).")
    out.append(" */")
    out.append("export function studentMlpLiteForward(input: Float32Array | number[]): Float32Array {")
    out.append("  if (input.length !== STUDENT_LITE_INPUT_DIM) {")
    out.append("    throw new Error(`Input length mismatch: got ${input.length} expected ${STUDENT_LITE_INPUT_DIM}`);")
    out.append("  }")
    out.append("  const W = getWeightsLite();")
    out.append("  let h: Float32Array = input instanceof Float32Array ? input : new Float32Array(input);")
    out.append("  let offset = 0;")
    out.append("  for (let l = 0; l < LAYER_SIZES_LITE.length; l++) {")
    out.append("    const [inSize, outSize] = LAYER_SIZES_LITE[l];")
    out.append("    const wOff = offset;")
    out.append("    const bOff = wOff + inSize * outSize;")
    out.append("    const next = new Float32Array(outSize);")
    out.append("    for (let i = 0; i < outSize; i++) {")
    out.append("      let s = W[bOff + i];")
    out.append("      const rowBase = wOff + i * inSize;")
    out.append("      for (let j = 0; j < inSize; j++) s += h[j] * W[rowBase + j];")
    out.append("      next[i] = l < LAYER_SIZES_LITE.length - 1 ? Math.max(0, s) : s;")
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
