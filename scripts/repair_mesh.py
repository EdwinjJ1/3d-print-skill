#!/usr/bin/env python3
"""
repair_mesh.py — Three-tier mesh repair: topology first, voxel last.

Topology repair preserves the original surface by fixing only broken areas.
Voxel remesh is a last resort that destroys all original triangles.

Usage:
    python3 repair_mesh.py input.stl --output output/fixed.stl
    python3 repair_mesh.py input.stl --output output/fixed.stl --tier 1  # force topology only
    python3 repair_mesh.py input.stl --output output/fixed.stl --json
"""

import argparse
import json
import sys
from pathlib import Path

try:
    import trimesh
    import numpy as np
except ImportError:
    print("ERROR: Missing dependencies. Run: pip install trimesh numpy")
    sys.exit(1)

try:
    import pymeshlab
    HAS_PYMESHLAB = True
except ImportError:
    HAS_PYMESHLAB = False


def _is_watertight(mesh) -> bool:
    return mesh.is_watertight and mesh.is_winding_consistent


def _mesh_stats(mesh) -> dict:
    return {
        "vertices": len(mesh.vertices),
        "faces": len(mesh.faces),
        "watertight": mesh.is_watertight,
        "winding_consistent": mesh.is_winding_consistent,
        "volume": float(mesh.volume),
        "surface_area": float(mesh.area),
        "bounding_box": [float(x) for x in mesh.bounding_box.extents],
        "components": len(mesh.split(only_watertight=False)),
    }


def tier1_topology_repair(input_path: str, output_path: str) -> dict:
    """
    Tier 1: Topology repair using PyMeshLab.
    Fixes only broken faces/edges, preserves 99%+ of original triangles.
    """
    if not HAS_PYMESHLAB:
        return {"success": False, "error": "pymeshlab not installed", "tier": 1}

    ms = pymeshlab.MeshSet()
    ms.load_new_mesh(input_path)

    orig_faces = ms.current_mesh().face_number()
    orig_verts = ms.current_mesh().vertex_number()

    # Remove tiny fragment components (noise from AI generators)
    ms.apply_filter('meshing_remove_connected_component_by_face_number',
                     mincomponentsize=100)

    # Clean duplicates
    ms.apply_filter('meshing_remove_duplicate_vertices')
    ms.apply_filter('meshing_remove_duplicate_faces')
    ms.apply_filter('meshing_remove_unreferenced_vertices')

    # Fix non-manifold geometry
    ms.apply_filter('meshing_repair_non_manifold_edges')
    ms.apply_filter('meshing_repair_non_manifold_vertices')

    # Close holes with conservative size
    try:
        ms.apply_filter('meshing_close_holes', maxholesize=100)
    except Exception:
        pass  # May fail if non-manifold edges remain

    # Re-orient normals
    ms.apply_filter('meshing_re_orient_faces_coherently')
    ms.apply_filter('apply_normal_normalization_per_face')

    # Save and validate with trimesh
    ms.save_current_mesh(output_path)

    result_mesh = trimesh.load(output_path, force="mesh")
    stats = _mesh_stats(result_mesh)

    return {
        "success": _is_watertight(result_mesh),
        "tier": 1,
        "method": "topology_repair",
        "original_faces": orig_faces,
        "original_vertices": orig_verts,
        "faces_delta": stats["faces"] - orig_faces,
        "vertices_delta": stats["vertices"] - orig_verts,
        **stats,
    }


def tier2_aggressive_topology(input_path: str, output_path: str) -> dict:
    """
    Tier 2: More aggressive topology repair.
    Iterates non-manifold repair + hole closing multiple times.
    """
    if not HAS_PYMESHLAB:
        return {"success": False, "error": "pymeshlab not installed", "tier": 2}

    ms = pymeshlab.MeshSet()
    ms.load_new_mesh(input_path)

    orig_faces = ms.current_mesh().face_number()
    orig_verts = ms.current_mesh().vertex_number()

    # Remove small components
    ms.apply_filter('meshing_remove_connected_component_by_face_number',
                     mincomponentsize=50)

    # Clean
    ms.apply_filter('meshing_remove_duplicate_vertices')
    ms.apply_filter('meshing_remove_duplicate_faces')

    # Iterative non-manifold repair (multiple passes)
    for _ in range(5):
        ms.apply_filter('meshing_repair_non_manifold_edges')
        ms.apply_filter('meshing_repair_non_manifold_vertices')

    # Merge close vertices to close micro-gaps
    ms.apply_filter('meshing_merge_close_vertices',
                     threshold=pymeshlab.PercentageValue(0.01))

    # Aggressive hole closing
    try:
        ms.apply_filter('meshing_close_holes', maxholesize=2000)
    except Exception:
        pass

    # Another round of non-manifold repair after hole closing
    for _ in range(3):
        ms.apply_filter('meshing_repair_non_manifold_edges')
        ms.apply_filter('meshing_repair_non_manifold_vertices')

    # Try closing remaining holes
    try:
        ms.apply_filter('meshing_close_holes', maxholesize=5000)
    except Exception:
        pass

    # Fix normals
    ms.apply_filter('meshing_re_orient_faces_coherently')
    ms.apply_filter('apply_normal_normalization_per_face')

    ms.save_current_mesh(output_path)

    result_mesh = trimesh.load(output_path, force="mesh")
    stats = _mesh_stats(result_mesh)

    return {
        "success": _is_watertight(result_mesh),
        "tier": 2,
        "method": "aggressive_topology_repair",
        "original_faces": orig_faces,
        "original_vertices": orig_verts,
        "faces_delta": stats["faces"] - orig_faces,
        "vertices_delta": stats["vertices"] - orig_verts,
        **stats,
    }


def tier3_voxel_remesh(input_path: str, output_path: str, pitch: float = 0.2) -> dict:
    """
    Tier 3: Voxel remesh — last resort.
    Destroys original triangulation. Use only when topology repair fails.
    """
    mesh = trimesh.load(input_path, force="mesh")

    orig_faces = len(mesh.faces)
    orig_verts = len(mesh.vertices)
    orig_volume = float(mesh.volume)
    orig_area = float(mesh.area)

    # Keep only significant components
    components = mesh.split(only_watertight=False)
    significant = [c for c in components if len(c.faces) > 100]
    if significant:
        merged = trimesh.util.concatenate(significant)
    else:
        merged = mesh
    trimesh.repair.fix_normals(merged)

    # Voxelize and reconstruct
    voxel = merged.voxelized(pitch=pitch)
    result = voxel.marching_cubes
    result.apply_transform(voxel.transform)
    trimesh.repair.fix_normals(result)

    # Apply HC Laplacian smoothing to reduce staircase artifacts
    if HAS_PYMESHLAB:
        tmp_path = output_path + ".tmp.stl"
        result.export(tmp_path)

        ms = pymeshlab.MeshSet()
        ms.load_new_mesh(tmp_path)

        for _ in range(10):
            ms.apply_filter('apply_coord_hc_laplacian_smoothing')

        # Simplify to reasonable face count
        current_faces = ms.current_mesh().face_number()
        target = min(orig_faces, current_faces)
        if current_faces > target * 1.5:
            ms.apply_filter('meshing_decimation_quadric_edge_collapse',
                            targetfacenum=target,
                            preservenormal=True,
                            preservetopology=True)

        ms.save_current_mesh(output_path)
        Path(tmp_path).unlink(missing_ok=True)
        result = trimesh.load(output_path, force="mesh")
    else:
        result.export(output_path)

    stats = _mesh_stats(result)
    volume_change = abs(stats["volume"] - orig_volume) / max(orig_volume, 1) * 100
    area_change = abs(stats["surface_area"] - orig_area) / max(orig_area, 1) * 100

    return {
        "success": _is_watertight(result),
        "tier": 3,
        "method": f"voxel_remesh_pitch_{pitch}mm",
        "warning": "Original triangulation destroyed. Surface quality degraded.",
        "original_faces": orig_faces,
        "original_vertices": orig_verts,
        "faces_delta": stats["faces"] - orig_faces,
        "vertices_delta": stats["vertices"] - orig_verts,
        "volume_change_pct": round(volume_change, 1),
        "surface_area_change_pct": round(area_change, 1),
        **stats,
    }


def repair(input_path: str, output_path: str, max_tier: int = 3,
           force_tier: int = 0, voxel_pitch: float = 0.2) -> dict:
    """
    Run repair with automatic tier escalation.
    Returns result dict with repair details.
    """
    # Check if already valid
    mesh = trimesh.load(input_path, force="mesh")
    if _is_watertight(mesh):
        return {
            "success": True,
            "tier": 0,
            "method": "already_valid",
            "message": "Mesh is already watertight. No repair needed.",
            **_mesh_stats(mesh),
        }

    original_stats = _mesh_stats(mesh)

    tiers = [
        (1, tier1_topology_repair),
        (2, tier2_aggressive_topology),
        (3, lambda i, o: tier3_voxel_remesh(i, o, pitch=voxel_pitch)),
    ]

    for tier_num, repair_fn in tiers:
        if force_tier and tier_num != force_tier:
            continue
        if tier_num > max_tier:
            break

        print(f"Trying Tier {tier_num}...", flush=True)
        result = repair_fn(input_path, output_path)

        if result["success"]:
            result["original_stats"] = original_stats
            print(f"Tier {tier_num} succeeded.", flush=True)
            return result
        else:
            print(f"Tier {tier_num} failed — mesh still not watertight.", flush=True)

    return {
        "success": False,
        "tier": max_tier,
        "method": "all_tiers_failed",
        "message": f"All repair tiers up to {max_tier} failed. Manual repair needed.",
        "original_stats": original_stats,
    }


def print_report(result: dict) -> None:
    print(f"\n{'='*60}")
    print(f"  Mesh Repair Report")
    print(f"{'='*60}")

    if result["success"]:
        print(f"  Status: REPAIRED (Tier {result['tier']})")
        print(f"  Method: {result['method']}")
    else:
        print(f"  Status: FAILED")
        print(f"  Message: {result.get('message', 'Unknown error')}")
        print(f"{'='*60}\n")
        return

    if result["tier"] == 0:
        print(f"  {result['message']}")
        print(f"{'='*60}\n")
        return

    print(f"\n  Geometry changes:")
    print(f"    Faces:    {result.get('original_faces', '?'):>10,} → {result.get('faces', '?'):>10,}  ({result.get('faces_delta', 0):+,})")
    print(f"    Vertices: {result.get('original_vertices', '?'):>10,} → {result.get('vertices', '?'):>10,}  ({result.get('vertices_delta', 0):+,})")

    orig = result.get("original_stats", {})
    if orig:
        vol_orig = orig.get("volume", 0)
        vol_new = result.get("volume", 0)
        area_orig = orig.get("surface_area", 0)
        area_new = result.get("surface_area", 0)
        if vol_orig > 0:
            vol_pct = (vol_new - vol_orig) / vol_orig * 100
            print(f"    Volume:   {vol_orig:>10,.1f} → {vol_new:>10,.1f} mm³  ({vol_pct:+.1f}%)")
        if area_orig > 0:
            area_pct = (area_new - area_orig) / area_orig * 100
            print(f"    Area:     {area_orig:>10,.1f} → {area_new:>10,.1f} mm²  ({area_pct:+.1f}%)")

    bb = result.get("bounding_box", [0, 0, 0])
    print(f"    BBox:     {bb[0]:.1f} × {bb[1]:.1f} × {bb[2]:.1f} mm")

    if result.get("warning"):
        print(f"\n  WARNING: {result['warning']}")

    if result["tier"] <= 2:
        print(f"\n  Quality: Original surface preserved (topology repair)")
    else:
        print(f"\n  Quality: Surface reconstructed (voxel remesh — detail loss expected)")

    print(f"{'='*60}\n")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Three-tier mesh repair: topology first, voxel last."
    )
    parser.add_argument("mesh_file", help="Path to input .stl or .3mf file")
    parser.add_argument("--output", "-o", required=True,
                        help="Path to save repaired mesh")
    parser.add_argument("--tier", type=int, default=0,
                        help="Force a specific tier (1, 2, or 3). 0 = auto-escalate.")
    parser.add_argument("--max-tier", type=int, default=3,
                        help="Maximum tier to attempt (default: 3)")
    parser.add_argument("--voxel-pitch", type=float, default=0.2,
                        help="Voxel pitch in mm for Tier 3 (default: 0.2)")
    parser.add_argument("--json", action="store_true", dest="json_output",
                        help="Output results as JSON")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    input_path = args.mesh_file
    output_path = args.output

    if not Path(input_path).exists():
        print(f"ERROR: File not found: {input_path}")
        sys.exit(1)

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)

    result = repair(
        input_path=input_path,
        output_path=output_path,
        max_tier=args.max_tier,
        force_tier=args.tier,
        voxel_pitch=args.voxel_pitch,
    )

    if args.json_output:
        print(json.dumps(result, indent=2))
    else:
        print_report(result)

    sys.exit(0 if result["success"] else 1)


if __name__ == "__main__":
    main()
