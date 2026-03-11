# Mesh Repair Methods for 3D Printing

## The Problem

AI-generated models (Meshy, Tripo, Rodin), 3D scans, and downloaded STLs often have
defects that prevent clean slicing: open edges, inconsistent normals, non-manifold
geometry, tiny fragment components. These must be fixed before printing.

## Three Approaches

### 1. Topology Repair (Preferred)

**How it works**: Identifies and fixes only the broken faces/edges. Leaves all
valid triangles untouched.

**Operations**:
- Remove small disconnected components (fragment noise)
- Fix non-manifold edges and vertices
- Close holes via local triangulation
- Re-orient face normals consistently
- Merge near-coincident vertices

**Pros**:
- Preserves original surface quality — fine detail, sharp edges, smooth curves
- Minimal geometry change (<1% of faces modified typically)
- Volume and surface area preserved within <1%
- Fast (seconds, not minutes)
- UV coordinates preserved if present

**Cons**:
- May fail on extreme cases (thousands of self-intersections)
- Cannot fix fundamentally broken topology (e.g. mesh is just a point cloud)

**Tools**: PyMeshLab, Formware, Polygonica, Netfabb, MeshMixer

**When to use**: Always try this first.

### 2. Voxel Remesh (Last Resort)

**How it works**: Converts the entire mesh to a 3D voxel grid, then reconstructs
a new surface using marching cubes. Optionally smoothed afterward.

**Pros**:
- Guarantees watertight output regardless of input quality
- Works on any mesh, no matter how broken

**Cons**:
- **Destroys 100% of original triangles** — output has zero correspondence to input
- Staircase/blocky artifacts at any practical resolution
- Laplacian smoothing removes stairs but also blurs sharp edges and fine detail
- Volume distortion (can change by 50-90%)
- Surface area distortion (often doubles)
- Very large file sizes at fine pitch
- Slow at high resolution

**Tools**: trimesh voxelized + marching_cubes, Blender Voxel Remesh

**When to use**: Only when topology repair fails completely.

### 3. Generalized Winding Number (Research)

**How it works** (Jacobson et al., 2013): Computes a "winding number" field for any
point in space relative to the mesh. For closed meshes the winding number is exactly
0 (outside) or 1 (inside). For broken meshes it degrades gracefully, providing a
robust inside/outside classification even with holes and self-intersections.

**Pros**:
- Handles arbitrarily broken input
- Uses global information to resolve ambiguities
- Better quality than voxel remesh for the same compute budget

**Cons**:
- Still requires surface extraction (some re-triangulation needed)
- More complex to implement
- Not widely available in consumer tools

**Tools**: libigl, Blender (internal), some research implementations

**When to use**: Future direction for Tier 2.5 between topology repair and voxel remesh.

---

## Real-World Comparison

Source: Meshy AI "Scholarly Turtle" model (374,645 faces, 59 components, not watertight)

| Method | Faces Changed | Volume Change | Surface Area Change | Visual Quality |
|--------|--------------|---------------|--------------------:|----------------|
| Formware (topology) | +97 (<0.03%) | 0.0% | 0.0% | Identical to original |
| Our Tier 1 (PyMeshLab) | ~+100 | ~0% | ~0% | Identical (but may not fully close) |
| Our Tier 3 (voxel 0.5mm) | 100% replaced | -96% | +96% | Blocky, staircase artifacts |
| Our Tier 3 (voxel 0.2mm + smooth) | 100% replaced | -96% | +96% | Smoother but detail lost |

Key insight: Formware added **97 faces** to fix the mesh. Voxel remesh replaced
all **374,645 faces**. The difference in output quality is dramatic.

---

## Tier Escalation Strategy

```
Input mesh
    │
    ▼
Tier 1: Topology repair (PyMeshLab)
    │ ── watertight? ── yes → DONE (quality: excellent)
    ▼ no
Tier 2: Aggressive topology (iterate + large holes)
    │ ── watertight? ── yes → DONE (quality: excellent)
    ▼ no
Tier 3: Voxel remesh 0.2mm + HC Laplacian smooth
    │ ── watertight? ── yes → DONE (quality: degraded, warn user)
    ▼ no
FAIL — manual repair needed (suggest Formware online or Meshmixer)
```

---

## References

- Attene, M. "As-exact-as-possible repair of unprintable STL files" (2016)
- Jacobson, A. et al. "Robust Inside-Outside Segmentation using Generalized Winding Numbers" (2013)
- Polygonica mesh healing: https://www.polygonica.com/mesh-healing
- Formware online repair: https://www.formware.co/onlinestlrepair
- Botsch, M. et al. "A Practical Guide to Polygon Mesh Repairing" (EUROGRAPHICS 2012)
