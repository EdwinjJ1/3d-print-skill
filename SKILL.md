---
name: 3d-print
version: 0.3.0
description: >-
  3D printing skill — use when the user wants to create, repair, validate, or
  prepare STL/3MF models for FDM printing. Covers: generating parametric models
  with manifold3d, repairing broken meshes (AI-generated, scanned, downloaded),
  validating manifold/watertight requirements, and export for Bambu Studio /
  PrusaSlicer / Cura. Triggers on "3D print", "STL", "3MF", "repair mesh",
  "fix STL", "non-manifold", "watertight", "slicer", "FDM", "print this part",
  "make 3D printable", "Meshy", "AI-generated model", "print bracket/mount/enclosure".
---

# 3D Print Skill

Two workflows: **Create** (design a new model) and **Repair** (fix an existing mesh).
Pick the right one based on user intent.

---

## Workflow A — Create a New Model

### Step 1 — Search for real specs

Never fabricate dimensions. Search first.

```bash
python3 scripts/search_specs.py "Canon EF 40mm f2.8 lens outer diameter"
```

If the script returns no concrete mm values (`status: no_instant_answer`),
use your `search_web` / `WebFetch` tool on the manufacturer's datasheet.
Only proceed once you have real numbers with a citable source.

### Step 2 — Generate geometry

Check presets first:
```bash
python3 scripts/generate_model.py --preset cube     # 20mm calibration cube
python3 scripts/generate_model.py --preset tube     # hollow cylinder
python3 scripts/generate_model.py --preset bracket  # box with through-hole
```

If no preset fits, write a custom script using manifold3d (see `references/manifold-examples.md`):

```python
import sys
sys.path.insert(0, "scripts")
import manifold3d as m3d
from generate_model import export_3mf, export_stl
from pathlib import Path

body = m3d.Manifold.cylinder(height=8.0, radius_low=34.0, circular_segments=64)
inner = m3d.Manifold.cylinder(height=8.2, radius_low=33.0, circular_segments=64)
result = body - inner.translate([0, 0, -0.1])

out = Path("output")
export_3mf(result, out / "lens_cap.3mf", name="lens_cap")
export_stl(result, out / "lens_cap.stl")
```

### Step 3 — Validate

```bash
python3 scripts/validate_mesh.py output/model.stl
```

If validation fails, fix the root cause in the build script — do not rely on `--fix`.

### Step 4 — Slice

Import `.3mf` into Bambu Studio / PrusaSlicer / Cura.
Expected: 0 non-manifold errors, 0 open edges.

---

## Workflow B — Repair an Existing Mesh

Use this when the user provides a broken STL/3MF (from Meshy AI, scanned, downloaded, etc.).

### Step 1 — Diagnose

```bash
python3 scripts/validate_mesh.py input.stl --json
```

Read the JSON output. Understand exactly what is broken before attempting any fix.

### Step 2 — Repair (topology-first strategy)

```bash
python3 scripts/repair_mesh.py input.stl --output output/fixed.stl
```

The repair script uses a **three-tier strategy** (see `references/mesh-repair.md` for rationale):

**Tier 1 — Topology repair (preferred)**
Fixes only the broken faces/edges while preserving 99%+ of original triangles.
Operations: remove small components, fix normals, repair non-manifold edges/vertices,
close holes via local triangulation, merge close vertices.
Result: original surface quality fully preserved.

**Tier 2 — Topology repair + aggressive hole closing**
If Tier 1 fails, increases hole-closing aggressiveness and iterates
non-manifold repair multiple times.

**Tier 3 — Voxel remesh (last resort)**
Only if topology repair cannot close all holes.
Voxelizes the mesh and reconstructs via marching cubes + smoothing.
**Warning**: destroys original triangulation, creates surface artifacts,
loses fine detail. Only use when nothing else works.

The script automatically escalates through tiers and reports which tier succeeded.

### Step 3 — Validate the repair

```bash
python3 scripts/validate_mesh.py output/fixed.stl --compare input.stl
```

The `--compare` flag checks geometric preservation:
- Vertex/face count delta (Tier 1 should be <1% change)
- Volume preservation (should be within 1%)
- Surface area preservation (should be within 1%)
- Bounding box match

If volume or surface area changed significantly, the repair degraded the mesh.
Prefer a lower-tier repair that preserves geometry.

### Step 4 — Deliver

Report to the user:
- Which tier was used
- Before/after vertex and face counts
- Whether geometry was preserved or degraded
- The output file path

---

## Repair Philosophy

**Topology repair > Voxel remesh. Always.**

Voxel remesh (marching cubes) guarantees watertight output but destroys the original
mesh entirely — every triangle is replaced. This causes:
- Staircase artifacts (blocky surface)
- Loss of fine detail even after smoothing
- Volume/surface area distortion
- UV coordinate loss

Topology repair preserves the original surface by only modifying the broken areas
(<1% of faces typically). This is what professional tools like Formware, Polygonica,
and Netfabb do.

Real-world example (Meshy AI turtle, 374k faces):
- Formware (topology): added 97 faces, volume change 0%, surface area change 0%
- Voxel 0.5mm + smooth: replaced all 374k faces, volume changed 96%, blocky artifacts

Only fall back to voxel remesh for extreme cases (thousands of self-intersections
across the entire mesh where topology repair cannot converge).

---

## Reference Files

| File | Contents |
|------|----------|
| `references/formats.md` | STL vs 3MF vs STEP — when to use each |
| `references/tolerances.md` | FDM accuracy, shrinkage, fit clearances |
| `references/design-rules.md` | Manifold rules, wall thickness, overhang limits |
| `references/manifold-examples.md` | manifold3d API: extrusion, revolve, hull, chamfer, snap-fit, threads |
| `references/mesh-repair.md` | Repair method comparison: topology vs voxel vs winding number |

---

## Key Constraints

- **No fabricated dimensions** — search first, cite source
- **manifold3d for new geometry** — guarantees manifold output
- **Topology repair for existing meshes** — preserve original surface, fix only broken areas
- **Voxel remesh is last resort** — only when topology repair fails completely
- **3MF primary output** — ISO/IEC 25422:2025, manifold-safe
- **Validate after every change** — run `validate_mesh.py` and check results

---

## Common Errors

| Error | Cause | Fix |
|-------|-------|-----|
| "N non-manifold edges" in slicer | Bad boolean or broken source mesh | For new models: use manifold3d. For imports: run `repair_mesh.py` |
| Blocky/staircase surface | Voxel remesh artifacts | Re-repair with topology-only method (Tier 1) |
| Volume changed after repair | Voxel remesh distorted geometry | Re-repair with topology-only, avoid Tier 3 |
| Hole too tight | FDM shrinks holes | Add +0.1–0.2mm radius (tolerances.md) |
| Overhangs fail | >45° unsupported | Redesign or add supports in slicer |
| `watertight: FAIL` after boolean | Subtracted body flush with face | Add Z-offset 0.1mm on subtracted body |
| `search_specs.py` empty | DDG has no entry | Use `search_web` on manufacturer datasheet |

---

## Install

```bash
git clone https://github.com/EdwinjJ1/3d-print-skill.git
ln -sf /path/to/3d-print-skill ~/.claude/skills/3d-print
```

## Dependencies

```bash
pip install manifold3d trimesh numpy requests pymeshlab networkx scikit-image
```
