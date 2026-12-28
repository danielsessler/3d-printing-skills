"""Find one flat cut that lets a part print as separate pieces with fewer supports."""

from __future__ import annotations

from typing import Any

import numpy as np

from .mesh import _orientation_candidates, _overhang_stats

_MAX_FACES = 100_000
_MAX_PIECES = 4
_MIN_JOINT_AREA_MM2 = 25.0
_MIN_PIECE_FRACTION = 0.02
_MIN_GAIN_MM2 = 20.0


def _problem_area(mesh, limit_deg: float) -> tuple[float, float]:
    """(overhang + over-long bridge area, support volume) as currently oriented."""
    stats = _overhang_stats(mesh, np.asarray(mesh.vertices, dtype=float), limit_deg)
    long_bridges = sum(b["area_mm2"] for b in stats["bridges"] if b["span_mm"] > stats["max_bridge_mm"])
    return stats["area_mm2"] + long_bridges, stats["estimated_support_volume_mm3"]


def _best_orientation(mesh, limit_deg: float, bed: list[float]) -> dict[str, Any] | None:
    from scipy.spatial.transform import Rotation

    best = None
    for cand in _orientation_candidates(mesh, np.asarray(mesh.vertices, dtype=float), limit_deg, bed):
        if not cand["fits_bed"] or cand["bed_contact_area_mm2"] < 20:
            continue
        turned = mesh.copy()
        matrix = np.eye(4)
        matrix[:3, :3] = Rotation.from_euler("xyz", cand["euler_xyz_deg"], degrees=True).as_matrix()
        turned.apply_transform(matrix)
        area, volume = _problem_area(turned, limit_deg)
        if best is None or area < best["area"] - 1e-6:
            best = {"area": area, "volume": volume, "euler_xyz_deg": cand["euler_xyz_deg"], "extents_mm": cand["extents_mm"], "mesh": turned}
    return best


def _cut_positions(mesh, axis: int) -> list[float]:
    """The middle plus the levels of the largest flat faces along an axis."""
    low, high = (float(v) for v in mesh.bounds[:, axis])
    flat = np.abs(mesh.face_normals[:, axis]) > 0.999
    levels = np.round(mesh.triangles_center[flat, axis], 2)
    unique, inverse = np.unique(levels, return_inverse=True)
    weights = np.bincount(inverse, weights=mesh.area_faces[flat]) if len(unique) else np.array([])
    positions = [float(unique[i]) for i in np.argsort(-weights)[:8]]
    positions.append(round((low + high) / 2.0, 2))
    return sorted({p for p in positions if low + 2.0 <= p <= high - 2.0})


def suggest_split(mesh, *, overhang_limit_deg: float, bed_mm: list[float]) -> dict[str, Any] | None:
    """Best single-plane split, or None when one piece prints about as well.

    Every returned number comes from actually cutting the mesh. Joint strength,
    appearance and assembly access are not evaluated. "meshes" holds the pieces
    in print orientation and is not JSON-serialisable.
    """
    import manifold3d
    import trimesh

    if not mesh.is_volume or len(mesh.faces) > _MAX_FACES:
        return None
    current_area, current_volume = _problem_area(mesh, overhang_limit_deg)
    extents = mesh.extents
    fits = bool(
        extents[2] <= bed_mm[2] + 0.05
        and sorted(extents[:2])[0] <= min(bed_mm[:2]) + 0.05
        and sorted(extents[:2])[1] <= max(bed_mm[:2]) + 0.05
    )
    if fits and current_area < _MIN_GAIN_MM2:
        return None
    whole = _best_orientation(mesh, overhang_limit_deg, bed_mm)
    whole_area = min([a for a in (current_area if fits else None, whole["area"] if whole else None) if a is not None], default=None)
    if whole_area is not None and whole_area < _MIN_GAIN_MM2:
        return None

    solid = manifold3d.Manifold(
        manifold3d.Mesh(
            vert_properties=np.asarray(mesh.vertices, dtype=np.float32),
            tri_verts=np.asarray(mesh.faces, dtype=np.uint32),
        )
    )
    if solid.status() != manifold3d.Error.NoError or solid.is_empty():
        return None

    rough: list[tuple[float, int, float, list[Any], float]] = []
    for axis in range(3):
        normal = [0.0, 0.0, 0.0]
        normal[axis] = 1.0
        for position in _cut_positions(mesh, axis):
            halves = solid.split_by_plane(normal, position)
            joint = (sum(h.surface_area() for h in halves) - solid.surface_area()) / 2.0
            parts = [p for h in halves for p in h.decompose()]
            if not 2 <= len(parts) <= _MAX_PIECES or joint < _MIN_JOINT_AREA_MM2:
                continue
            if min(p.volume() for p in parts) < _MIN_PIECE_FRACTION * solid.volume():
                continue
            pieces = []
            for part in parts:
                raw = part.to_mesh()
                pieces.append(trimesh.Trimesh(np.asarray(raw.vert_properties)[:, :3], np.asarray(raw.tri_verts)))
            score = 20.0 * (len(pieces) - 2)
            for piece in pieces:
                options = _orientation_candidates(piece, np.asarray(piece.vertices, dtype=float), overhang_limit_deg, bed_mm)
                fitting = [o["overhang_area_mm2"] for o in options if o["fits_bed"]]
                score += min(fitting) if fitting else float("inf")
            if np.isfinite(score):
                rough.append((score, axis, position, pieces, joint))

    best = None
    # Larger joints win ties: they are easier to glue or screw.
    for _, axis, position, pieces, joint in sorted(rough, key=lambda r: (round(r[0], 1), -r[4]))[:6]:
        placed = [_best_orientation(p, overhang_limit_deg, bed_mm) for p in pieces]
        if any(p is None for p in placed):
            continue
        area = sum(p["area"] for p in placed)
        key = (round(area + 20.0 * (len(pieces) - 2), 1), -joint)
        if best is None or key < best["key"]:
            best = {"key": key, "axis": axis, "position": position, "placed": placed, "area": area, "joint": joint}
    if best is None:
        return None
    if whole_area is not None and (best["area"] > whole_area * 0.5 or whole_area - best["area"] < _MIN_GAIN_MM2):
        return None
    return {
        "axis": "xyz"[best["axis"]],
        "position_mm": round(best["position"], 2),
        "joint_area_mm2": round(best["joint"], 1),
        "needed_to_fit_bed": whole_area is None,
        "problem_area_now_mm2": round(current_area, 1),
        "problem_area_best_whole_mm2": round(whole_area, 1) if whole_area is not None else None,
        "problem_area_split_mm2": round(best["area"], 1),
        "support_volume_saved_mm3": round(max(0.0, current_volume - sum(p["volume"] for p in best["placed"])), 1),
        "pieces": [{"euler_xyz_deg": p["euler_xyz_deg"], "extents_mm": p["extents_mm"]} for p in best["placed"]],
        "meshes": [p["mesh"] for p in best["placed"]],
    }
