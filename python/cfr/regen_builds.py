"""Rigenera i /tmp/build_*.json mancanti dai preset Python e da build_*/result.json."""
import json
import sys
from pathlib import Path

sys.path.insert(0, '/Users/flaviacasini/claude-bot/sandboxes/valerio/hex-tactics/python')
from hex_tactics.data.presets import PRESETS

# Mapping nome /tmp → source
RESULTS_ROOT = Path('/Users/flaviacasini/claude-bot/sandboxes/valerio/hex-tactics/python/cfr/nightly_results')

def serialize_skill(s):
    out = {"modifier": s.modifier, "level": s.level}
    if s.classe_oggetto: out["classe_oggetto"] = s.classe_oggetto
    if s.azione: out["azione"] = s.azione
    if s.abilita: out["abilita"] = s.abilita
    if s.oggetto_specifico: out["oggetto_specifico"] = s.oggetto_specifico
    return out

def from_preset(preset_id):
    p = next((p for p in PRESETS if p.id == preset_id), None)
    if not p: return None
    return {
        "weapon": p.weapon, "offhand": p.offhand, "armor": p.armor,
        "skills": [serialize_skill(s) for s in p.skills],
        "thrown_inventory": list(p.thrown_inventory),
        "backup_weapon": p.backup_weapon,
    }

def from_result_json(dirname):
    rj = RESULTS_ROOT / dirname / "result.json"
    if not rj.exists(): return None
    d = json.load(open(rj))
    return d.get("build_a") or d.get("build")

# Mapping: target → source
mappings = {
    "/tmp/build_arc_preset.json":           ("preset", "arciere"),
    "/tmp/build_spa_preset.json":           ("preset", "spadaccino"),
    "/tmp/build_tank_preset.json":          ("preset", "tank"),
    "/tmp/build_lanciere.json":             ("result", "build_lanciere_2m"),
    "/tmp/build_balestra.json":             ("result", "build_balestriere_v2"),
    "/tmp/build_giavellottiere.json":       ("result", "build_giavellottiere"),
    "/tmp/build_ascia_2h.json":             ("result", "build_ascia_2h_pesante"),
    "/tmp/build_spadone_2h.json":           ("result", "build_spada_lunga_2h_pesante"),
    "/tmp/build_spa_scudo.json":            ("result", "build_duelist_spada_pugnale"),
    # Mancante: ascia1h_lanciatore — cerca in altre dirs
    # "/tmp/build_ascia1h_lanciatore.json": no source available
}

# Auto-fix: estrai ascia1h dal preset TS se possibile (post-D-046 ha ascia1h_lanciatore)
# Per ora skippiamo i matchup ascia1h.

for target, (kind, name) in mappings.items():
    if Path(target).exists():
        print(f"  ✓ {target} (esiste)")
        continue
    if kind == "preset":
        b = from_preset(name)
    else:
        b = from_result_json(name)
    if b is None:
        print(f"  ✗ {target} ← {name}: SKIP (source mancante)")
        continue
    with open(target, "w") as f:
        json.dump(b, f, indent=2)
    print(f"  ✓ {target} ← {name}")

print("\nDone. /tmp/build_*.json:")
import glob
for f in sorted(glob.glob('/tmp/build_*.json')):
    print(f"  {f}")
