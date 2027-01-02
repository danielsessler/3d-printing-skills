"""Mesh loading and geometric printability measurements.

Everything here is deterministic and headless. Numbers are facts about the mesh;
interpretation against a use case happens in rules.py.
"""

from __future__ import annotations

import math
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

# 24 proper 90-degree rotations (signed permutation matrices with det +1).
def _axis_rotations() -> list[tuple[np.ndarray, str]]:
    import itertools

    mats: list[tuple[np.ndarray, str]] = []
    perms = [(0, 1, 2), (0, 2, 1), (1, 0, 2), (1, 2, 0), (2, 0, 1), (2, 1, 0)]
    for perm in perms:
        for signs in itertools.product((1, -1), repeat=3):
            m = np.zeros((3, 3))
            for row, (col, sign) in enumerate(zip(perm, signs)):
                m[row, col] = sign
            if np.linalg.det(m) > 0:
                mats.append((m, f"perm={perm} signs={signs}"))
    return mats


_AXIS_ROTATIONS = _axis_rotations()


_THREE_MF_UNIT_SCALE = {
    "micron": 0.001,
    "millimeter": 1.0,
    "centimeter": 10.0,
    "inch": 25.4,
    "foot": 304.8,
    "meter": 1000.0,
}


def _three_mf_unit_scale(path: Path) -> float:
    """Read the 3MF model unit attribute; trimesh may return raw coordinates."""
    try:
        import xml.etree.ElementTree as ET
        import zipfile

        with zipfile.ZipFile(path) as zf:
            for name in zf.namelist():
                if name.lower().endswith(".model"):
                    root = ET.fromstring(zf.read(name))
                    unit = str(root.attrib.get("unit", "millimeter")).strip().lower()
                    return _THREE_MF_UNIT_SCALE.get(unit, 1.0)
    except Exception:
        return 1.0
    return 1.0


def _drop_slivers(mesh):
    """Close seams caused by zero-area triangles in CAD tessellation.

    Only points closer than 0.0001 mm are merged, and only when that alone gives
    a closed solid, so real holes and bad normals are still reported.
    """
    if mesh.is_watertight:
        return mesh
    cleaned = mesh.copy()
    cleaned.merge_vertices(digits_vertex=4)
    cleaned.update_faces(cleaned.nondegenerate_faces())
    cleaned.remove_unreferenced_vertices()
    if not (len(cleaned.faces) and cleaned.is_volume):
        return mesh
    cleaned.metadata["slivers_removed"] = True
    return cleaned


def load_mesh(path: str | Path):
    """Load STL/3MF/OBJ/PLY/STEP as a single trimesh.Trimesh (mm)."""
    import trimesh

    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Model not found: {p}")
    suffix = p.suffix.lower()
    if suffix in {".step", ".stp"}:
        return _load_step(p)
    if suffix == ".obj":
        # UV/normal seams split vertices in OBJ; merge them back so topology is closed.
        loaded = trimesh.load(str(p), force="mesh", process=False)
        if isinstance(loaded, trimesh.Trimesh):
            loaded.merge_vertices(merge_tex=True, merge_norm=True)
    else:
        loaded = trimesh.load(str(p), force="mesh", process=False)
    if isinstance(loaded, trimesh.Scene):
        geoms = [g for g in loaded.geometry.values() if isinstance(g, trimesh.Trimesh)]
        if not geoms:
            raise ValueError(f"No mesh geometry found in {p}")
        loaded = trimesh.util.concatenate(geoms)
    if not isinstance(loaded, trimesh.Trimesh) or len(loaded.faces) == 0:
        raise ValueError(f"No triangle mesh found in {p} (supported: STL, 3MF, OBJ, PLY, STEP)")
    # Checked before processing, which would silently drop the affected triangles.
    if not np.isfinite(loaded.vertices).all():
        raise ValueError(f"{p} contains invalid coordinates (NaN or infinity); export it again")
    if suffix != ".obj":
        loaded.process()
    if suffix == ".3mf":
        scale = _three_mf_unit_scale(p)
        if scale != 1.0:
            loaded.apply_scale(scale)
    return _drop_slivers(loaded)


def _load_step(path: Path):
    """Convert STEP to STL with build123d (OCCT) and load the mesh."""
    try:
        from build123d import export_stl, import_step
    except Exception as exc:  # pragma: no cover - depends on optional install
        raise RuntimeError(
            "STEP input needs build123d, which is installed by setup-3d-printing. "
            "Install the shared environment first or pass an STL/3MF."
        ) from exc
    shape = import_step(str(path))
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "converted.stl"
        export_stl(shape, str(out))
        return load_mesh(out)


def _face_angles_deg(normals: np.ndarray) -> np.ndarray:
    """Overhang angle from vertical: 0 = vertical wall, 90 = flat ceiling."""
    nz = np.clip(normals[:, 2], -1.0, 1.0)
    return np.degrees(np.arcsin(np.clip(-nz, 0.0, 1.0)))


def _holds_ceiling(triangle: np.ndarray, normal: np.ndarray, ceiling_z: float) -> bool:
    """Whether an adjacent face is a wall that reaches down from the ceiling."""
    low, high = float(triangle[:, 2].min()), float(triangle[:, 2].max())
    return abs(float(normal[2])) <= 0.5 and low < ceiling_z - 0.25 and high >= ceiling_z - 0.5


def _bridge_span(triangles: np.ndarray, areas: np.ndarray, edges: np.ndarray, supported: np.ndarray) -> float | None:
    """Longest unsupported span of a flat ceiling, or None when part of it is a cantilever.

    From points spread over the ceiling, lines are followed in both directions to
    its boundary. A point is bridged when some line ends on a supporting wall at
    both ends; a cap around a post has walls too, but only at one end.
    """
    if supported.sum() < 2 or areas.sum() <= 0:
        return None
    rng = np.random.default_rng(0)
    pick = rng.choice(len(triangles), size=128, p=areas / areas.sum())
    u, v = rng.random((2, len(pick)))
    flip = u + v > 1
    u[flip], v[flip] = 1 - u[flip], 1 - v[flip]
    corner = triangles[pick]
    points = corner[:, 0] + u[:, None] * (corner[:, 1] - corner[:, 0]) + v[:, None] * (corner[:, 2] - corner[:, 0])

    # Straight across from the supports first, plus evenly spread directions.
    along = edges[supported][:, 1] - edges[supported][:, 0]
    across = np.degrees(np.arctan2(along[:, 0], -along[:, 1])) % 180
    walls = np.unique(np.round(across))
    if len(walls) > 12:
        walls = walls[np.linspace(0, len(walls) - 1, 12).astype(int)]
    angles = np.radians(np.unique(np.concatenate([walls, np.arange(0, 180, 22.5)])))

    start, step = edges[:, 0], edges[:, 1] - edges[:, 0]
    best = np.full(len(points), np.inf)
    offset = start[None] - points[:, None]
    for angle in angles:
        d = np.array([np.cos(angle), np.sin(angle)])
        cross = d[0] * step[:, 1] - d[1] * step[:, 0]
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (offset[:, :, 0] * step[:, 1] - offset[:, :, 1] * step[:, 0]) / cross
            w = (offset[:, :, 0] * d[1] - offset[:, :, 1] * d[0]) / cross
        hit = (np.abs(cross) > 1e-9) & (w >= -1e-6) & (w <= 1 + 1e-6)
        ahead = np.where(hit & (t >= 0), t, np.inf)
        behind = np.where(hit & (t < 0), -t, np.inf)
        i, j = ahead.argmin(axis=1), behind.argmin(axis=1)
        rows = np.arange(len(points))
        length = ahead[rows, i] + behind[rows, j]
        ok = np.isfinite(length) & supported[i] & supported[j]
        best = np.where(ok, np.minimum(best, length), best)
    bridged = np.isfinite(best)
    # A few points beside a corner or facet may miss; they do not make a cantilever.
    if bridged.mean() >= 0.95:
        return float(best[bridged].max())
    # Nor does the ragged open end of a narrow groove, which lies right beside its walls.
    if bridged.mean() < 0.6:
        return None
    rest, a, run = points[~bridged], start[supported], step[supported]
    t = ((rest[:, None] - a[None]) * run[None]).sum(axis=2) / np.maximum((run**2).sum(axis=1), 1e-12)
    nearest = a[None] + np.clip(t, 0, 1)[:, :, None] * run[None]
    close = np.linalg.norm(rest[:, None] - nearest, axis=2).min(axis=1) <= 1.5
    return float(best[bridged].max()) if close.all() else None


def _classify_bridges(mesh, verts: np.ndarray, normals: np.ndarray, faces: np.ndarray, horizontal: np.ndarray) -> tuple[set[int], list[dict[str, Any]]]:
    """Split horizontal downward faces into true bridges (held by walls at both
    ends) and cantilevered ceilings."""
    horiz_idx = set(int(i) for i in np.where(horizontal)[0])
    if not horiz_idx:
        return set(), []
    # Edge -> faces map (only build the edges we need).
    edge_faces: dict[tuple[int, int], list[int]] = {}
    for fi in horiz_idx:
        a, b, c = faces[fi]
        for e0, e1 in ((int(a), int(b)), (int(b), int(c)), (int(c), int(a))):
            key = (e0, e1) if e0 < e1 else (e1, e0)
            edge_faces.setdefault(key, []).append(fi)
    # Also map edges of horizontal faces to all faces touching those edges so we
    # can see supporting vertical walls.
    all_edge_map: dict[tuple[int, int], list[int]] = {}
    for fi in range(len(faces)):
        a, b, c = faces[fi]
        for e0, e1 in ((int(a), int(b)), (int(b), int(c)), (int(c), int(a))):
            key = (e0, e1) if e0 < e1 else (e1, e0)
            if key in edge_faces:
                all_edge_map.setdefault(key, []).append(fi)

    cluster_adj: dict[int, set[int]] = {i: set() for i in horiz_idx}
    for fs in edge_faces.values():
        for i in fs:
            for j in fs:
                if i != j:
                    cluster_adj[i].add(j)
    seen: set[int] = set()
    bridge_faces: set[int] = set()
    reports: list[dict[str, Any]] = []
    face_z = verts[faces]  # (F, 3, 3)
    for start in sorted(horiz_idx):
        if start in seen:
            continue
        stack = [start]
        cluster: list[int] = []
        seen.add(start)
        while stack:
            cur = stack.pop()
            cluster.append(cur)
            for nb in cluster_adj[cur]:
                if nb not in seen:
                    seen.add(nb)
                    stack.append(nb)
        cset = set(cluster)
        fz = face_z[cluster].reshape(-1, 3)
        z_c = float(fz[:, 2].mean())
        cluster_center = fz.mean(axis=0)
        edges: list[tuple[int, int]] = []
        supported: list[bool] = []
        for fi in cluster:
            a, b, c = faces[fi]
            for e0, e1 in ((int(a), int(b)), (int(b), int(c)), (int(c), int(a))):
                key = (e0, e1) if e0 < e1 else (e1, e0)
                if len(edge_faces[key]) > 1:
                    continue  # inside the ceiling
                edges.append(key)
                supported.append(any(_holds_ceiling(verts[faces[nb]], normals[nb], z_c) for nb in all_edge_map.get(key, []) if nb not in cset))
        span = _bridge_span(verts[faces[cluster]][:, :, :2], np.asarray(mesh.area_faces[cluster]), verts[np.array(edges, dtype=int).reshape(-1, 2)][:, :, :2], np.array(supported, dtype=bool))
        if span is not None:
            bridge_faces.update(cluster)
            area = float(np.sum(mesh.area_faces[cluster]))
            reports.append(
                {
                    "span_mm": round(float(span), 2),
                    "area_mm2": round(area, 2),
                    "z_mm": round(z_c, 2),
                    "x": round(float(cluster_center[0]), 2),
                    "y": round(float(cluster_center[1]), 2),
                }
            )
    reports.sort(key=lambda r: -r["area_mm2"])
    return bridge_faces, reports


def _overhang_stats(mesh, verts: np.ndarray, limit_deg: float) -> dict[str, Any]:
    normals = mesh.face_normals
    faces = np.asarray(mesh.faces)
    centroids = verts[faces].mean(axis=1)
    areas = mesh.area_faces
    z_min = float(verts[:, 2].min())
    angles = _face_angles_deg(normals)
    downward = normals[:, 2] < -1e-4
    bed = (np.abs(centroids[:, 2] - z_min) < 0.08) & (normals[:, 2] < -0.5)
    # Small angular tolerance so exact 45-degree chamfers do not fail on float noise.
    angle_tol = 0.5
    over_all = downward & (~bed) & (angles > limit_deg + angle_tol)
    horizontal = over_all & (angles > 78.0)
    bridge_face_set, bridges = _classify_bridges(mesh, verts, normals, faces, horizontal)
    if bridge_face_set:
        bridge_mask = np.zeros(len(faces), dtype=bool)
        bridge_mask[list(bridge_face_set)] = True
        over = over_all & (~bridge_mask)
        bridge_area = float(areas[bridge_mask].sum())
    else:
        over = over_all
        bridge_area = 0.0
    support_area = float(areas[over].sum())
    projected = float((areas[over] * np.abs(normals[over, 2])).sum())
    if support_area > 0:
        heights = np.maximum(centroids[over, 2] - z_min, 0.0)
        support_volume = float((areas[over] * np.abs(normals[over, 2]) * heights).sum() * 0.12)
    else:
        support_volume = 0.0
    worst_angle = float(angles[over].max()) if np.any(over) else 0.0
    spots: list[dict[str, Any]] = []
    if np.any(over):
        idx = np.where(over)[0]
        order = idx[np.argsort(-areas[idx])][:8]
        for i in order:
            c = centroids[i]
            spots.append(
                {
                    "x": round(float(c[0]), 2),
                    "y": round(float(c[1]), 2),
                    "z": round(float(c[2]), 2),
                    "area_mm2": round(float(areas[i]), 2),
                    "angle_deg": round(float(angles[i]), 1),
                }
            )
    return {
        "limit_deg": limit_deg,
        "angle_tolerance_deg": angle_tol,
        "area_mm2": round(support_area, 2),
        "projected_area_mm2": round(projected, 2),
        "bridge_area_mm2": round(bridge_area, 2),
        "bridges": bridges,
        "max_bridge_mm": 20.0,
        "worst_angle_deg": round(worst_angle, 1),
        "estimated_support_volume_mm3": round(support_volume, 1),
        "spots": spots,
    }


def _first_hits(mesh, origins: np.ndarray, directions: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Distance to the first surface along each ray and that surface's normal Z; NaN when nothing is hit."""
    distances, normal_z = np.full(len(origins), np.nan), np.full(len(origins), np.nan)
    if mesh.is_volume:
        import manifold3d

        solid = manifold3d.Manifold(
            manifold3d.Mesh64(np.asarray(mesh.vertices, dtype=np.float64), np.asarray(mesh.faces, dtype=np.uint64))
        )
        if solid.status() == manifold3d.Error.NoError and not solid.is_empty():
            reach = 2.0 * float(np.linalg.norm(mesh.extents))
            for i, (origin, direction) in enumerate(zip(origins, directions)):
                hits = solid.ray_cast(tuple(origin), tuple(origin + direction * reach))
                if hits:
                    distances[i] = np.linalg.norm(np.asarray(hits[0].position) - origin)
                    normal_z[i] = hits[0].normal[2]
            return distances, normal_z

    # Broken meshes fail anyway; this slower path still points at their thin spots.
    import trimesh

    intersector = trimesh.ray.ray_triangle.RayMeshIntersector(mesh)
    locations, rays, triangles = intersector.intersects_location(origins, directions, multiple_hits=False)
    for location, ray, triangle in zip(locations, rays, triangles):
        distance = float(np.linalg.norm(location - origins[ray]))
        if not distance >= distances[ray]:
            distances[ray], normal_z[ray] = distance, mesh.face_normals[triangle, 2]
    return distances, normal_z


def _thickness_stats(
    mesh, verts: np.ndarray, threshold_mm: float, *, floors: bool = False, max_samples: int = 1500
) -> dict[str, Any]:
    """Thickness behind upright faces, or behind flat top and bottom faces with floors=True."""
    if not mesh.is_volume and len(mesh.faces) > 100_000:
        max_samples = 100
    normals = mesh.face_normals
    centroids = verts[mesh.faces].mean(axis=1)
    areas = mesh.area_faces
    z_min = float(verts[:, 2].min())
    # Near-vertical faces (normal within ~45 deg of horizontal)
    if floors:
        candidates = np.where(np.abs(normals[:, 2]) > 0.95)[0]
    else:
        candidates = np.where((np.abs(normals[:, 2]) < 0.72) & (centroids[:, 2] > z_min + 0.1))[0]
    if len(candidates) == 0:
        return {
            "threshold_mm": threshold_mm,
            "samples": 0,
            "thin_samples": 0,
            "thin_fraction": 0.0,
            "min_mm": None,
            "p5_mm": None,
            "spots": [],
            "method": "ray_cast_inward",
        }
    if len(candidates) > max_samples:
        # Sample the largest faces (where thin walls matter most) plus a stride
        # over the rest so small features are not missed.
        order_area = candidates[np.argsort(-areas[candidates])][: max_samples // 2]
        rest = np.setdiff1d(candidates, order_area, assume_unique=False)
        stride = rest[np.linspace(0, len(rest) - 1, max_samples - len(order_area)).astype(int)] if len(rest) else rest
        candidates = np.unique(np.concatenate([order_area, stride]))
    offset = 0.001  # start just inside the surface (mm) so ultra-thin walls are still hit
    origins = centroids[candidates] - normals[candidates] * offset
    directions = -normals[candidates]
    thicknesses = np.full(len(candidates), np.nan)
    try:
        distances, hit_nz = _first_hits(mesh, origins, directions)
        # A sloped face behind a flat one is a tapering edge, not a flat section.
        usable = np.abs(hit_nz) >= 0.95 if floors else np.isfinite(distances)
        thicknesses[usable] = distances[usable] + offset
    except Exception:
        return {
            "threshold_mm": threshold_mm,
            "samples": 0,
            "thin_samples": 0,
            "thin_fraction": 0.0,
            "min_mm": None,
            "p5_mm": None,
            "spots": [],
            "method": "ray_cast_inward_failed",
        }
    valid = ~np.isnan(thicknesses)
    values = thicknesses[valid]
    if len(values) == 0:
        return {
            "threshold_mm": threshold_mm,
            "samples": 0,
            "thin_samples": 0,
            "thin_fraction": 0.0,
            "min_mm": None,
            "p5_mm": None,
            "spots": [],
            "method": "ray_cast_inward",
        }
    thin_mask = values < threshold_mm
    spots: list[dict[str, Any]] = []
    if np.any(thin_mask):
        valid_indices = np.where(valid)[0]
        thin_idx = valid_indices[np.where(thin_mask)[0]]
        order = thin_idx[np.argsort(thicknesses[thin_idx])][:8]
        for idx in order:
            c = centroids[candidates[idx]]
            spots.append(
                {
                    "x": round(float(c[0]), 2),
                    "y": round(float(c[1]), 2),
                    "z": round(float(c[2]), 2),
                    "thickness_mm": round(float(thicknesses[idx]), 2),
                    "face_area_mm2": round(float(areas[candidates[idx]]), 2),
                }
            )
    sampled_areas = areas[candidates[valid]]
    total_area = float(sampled_areas.sum())
    thin_area = float(sampled_areas[thin_mask].sum())
    return {
        "threshold_mm": threshold_mm,
        "samples": int(len(values)),
        "thin_samples": int(thin_mask.sum()),
        "thin_fraction": round(float(thin_mask.sum() / len(values)), 4),
        "thin_area_fraction": round(thin_area / total_area, 4) if total_area > 0 else 0.0,
        "thin_area_mm2": round(thin_area, 2),
        "min_mm": round(float(np.min(values)), 3),
        "p5_mm": round(float(np.percentile(values, 5)), 3),
        "spots": spots,
        "method": "ray_cast_inward",
    }


def _contact_and_bodies(mesh, verts: np.ndarray) -> dict[str, Any]:
    normals = mesh.face_normals
    centroids = verts[mesh.faces].mean(axis=1)
    areas = mesh.area_faces
    z_min = float(verts[:, 2].min())
    bed_faces = (np.abs(centroids[:, 2] - z_min) < 0.08) & (normals[:, 2] < -0.5)
    bed_contact_area = float(areas[bed_faces].sum())
    parts = list(mesh.split(only_watertight=False))
    # Identify enclosed inward-facing shells (sealed cavities) so they are not
    # counted as floating bodies.
    info = []
    for idx, part in enumerate(parts):
        bmin = part.bounds[0]
        bmax = part.bounds[1]
        try:
            signed_vol = float(part.volume) if part.is_watertight else 0.0
        except Exception:
            signed_vol = 0.0
        info.append((idx, part, bmin, bmax, signed_vol))
    cavity_ids: set[int] = set()
    for idx, part, bmin, bmax, signed_vol in info:
        if signed_vol >= 0:
            continue
        for jdx, other, omin, omax, ovol in info:
            if idx == jdx or ovol <= 0:
                continue
            contained = (
                omin[0] - 0.01 <= bmin[0]
                and omin[1] - 0.01 <= bmin[1]
                and omin[2] - 0.01 <= bmin[2]
                and omax[0] + 0.01 >= bmax[0]
                and omax[1] + 0.01 >= bmax[1]
                and omax[2] + 0.01 >= bmax[2]
            )
            if contained:
                cavity_ids.add(idx)
                break
    bodies: list[dict[str, Any]] = []
    for idx, part, bmin, bmax, signed_vol in info:
        if idx in cavity_ids:
            continue
        bodies.append(
            {
                "volume_mm3": round(float(abs(signed_vol)), 2) if part.is_volume else None,
                "min_z_mm": round(float(bmin[2]), 3),
                "touches_bed": bool(bmin[2] <= z_min + 0.05),
                "extents_mm": [round(float(x), 2) for x in part.extents],
            }
        )
    floating = [b for b in bodies if not b["touches_bed"]]
    return {
        "body_count": len(bodies),
        "bodies": bodies,
        "cavities": len(cavity_ids),
        "floating_components": len(floating),
        "bed_contact_area_mm2": round(bed_contact_area, 2),
        "z_min_mm": round(z_min, 3),
        "seated_at_z0": bool(abs(z_min) <= 0.05),
    }


def _orientation_candidates(mesh, verts: np.ndarray, limit_deg: float, bed_mm: list[float]) -> list[dict[str, Any]]:
    normals = mesh.face_normals
    areas = mesh.area_faces
    results: list[dict[str, Any]] = []
    seen_keys: set[tuple] = set()
    for matrix, label in _AXIS_ROTATIONS:
        rv = verts @ matrix.T
        rn = normals @ matrix.T
        ext = rv.max(axis=0) - rv.min(axis=0)
        z_min = float(rv[:, 2].min())
        angles = _face_angles_deg(rn)
        down = rn[:, 2] < -1e-4
        centroids = rv[mesh.faces].mean(axis=1)
        bed = (np.abs(centroids[:, 2] - z_min) < 0.08) & (rn[:, 2] < -0.5)
        over = down & (~bed) & (angles > limit_deg + 0.5)
        overhang_area = float(areas[over].sum())
        contact = float(areas[bed].sum())
        fits = bool(
            ext[0] <= bed_mm[0] + 0.05 and ext[1] <= bed_mm[1] + 0.05 and ext[2] <= bed_mm[2] + 0.05
        )
        # Deduplicate yaw rotations with the same down direction and bed fit.
        dedupe_key = (tuple(np.round(matrix[2], 3)), fits)
        if dedupe_key in seen_keys:
            continue
        seen_keys.add(dedupe_key)
        # Quality: minimize overhang; prefer bed contact; shorter is cheaper.
        score = overhang_area * 3.0 - min(contact, 5000.0) * 0.05 + float(ext[2]) * 0.2
        if not fits:
            score += 1e9
        results.append(
            {
                "rotation_matrix": matrix,
                "label": label,
                "overhang_area_mm2": round(overhang_area, 2),
                "bed_contact_area_mm2": round(contact, 2),
                "height_mm": round(float(ext[2]), 2),
                "extents_mm": [round(float(x), 2) for x in ext],
                "fits_bed": fits,
                "score": score,
            }
        )
    results.sort(key=lambda r: r["score"])
    out: list[dict[str, Any]] = []
    import warnings

    from scipy.spatial.transform import Rotation

    for r in results[:4]:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            euler = Rotation.from_matrix(r["rotation_matrix"]).as_euler("xyz", degrees=True)
        out.append(
            {
                "euler_xyz_deg": [round(float(x), 1) for x in euler],
                "overhang_area_mm2": r["overhang_area_mm2"],
                "bed_contact_area_mm2": r["bed_contact_area_mm2"],
                "height_mm": r["height_mm"],
                "extents_mm": r["extents_mm"],
                "fits_bed": r["fits_bed"],
            }
        )
    return out


def analyze_mesh(
    mesh,
    *,
    overhang_limit_deg: float = 45.0,
    nozzle_mm: float = 0.4,
    min_wall_mm: float = 1.2,
    bed_mm: list[float] | None = None,
) -> dict[str, Any]:
    """Measure a trimesh.Trimesh without interpreting use-case rules."""
    bed = list(bed_mm) if bed_mm else [220.0, 220.0, 250.0]
    if len(bed) != 3:
        raise ValueError("bed_mm must be [x, y, z] in millimetres")
    try:
        bed = [float(v) for v in bed]
    except (TypeError, ValueError) as exc:
        raise ValueError("bed_mm values must be numbers") from exc
    if any((not math.isfinite(v)) or v <= 0 for v in bed):
        raise ValueError("bed_mm values must be positive finite numbers")
    verts = np.asarray(mesh.vertices, dtype=float)
    extents = verts.max(axis=0) - verts.min(axis=0)
    z_min = float(verts[:, 2].min())
    bounds = [[round(float(x), 3) for x in mesh.bounds[0]], [round(float(x), 3) for x in mesh.bounds[1]]]
    bodies = _contact_and_bodies(mesh, verts)
    overhang = _overhang_stats(mesh, verts, overhang_limit_deg)
    thin = _thickness_stats(mesh, verts, min_wall_mm)
    thin_floors = _thickness_stats(mesh, verts, min_wall_mm, floors=True)
    orientations = _orientation_candidates(mesh, verts, overhang_limit_deg, bed)
    tol = 0.05
    fits_current = bool(extents[0] <= bed[0] + tol and extents[1] <= bed[1] + tol and extents[2] <= bed[2] + tol)
    fits_rotated_xy = bool(extents[1] <= bed[0] + tol and extents[0] <= bed[1] + tol and extents[2] <= bed[2] + tol)
    volume = float(abs(mesh.volume))
    warned_winding = bool(not mesh.is_winding_consistent)
    result: dict[str, Any] = {
        "triangles": int(len(mesh.faces)),
        "vertices": int(len(mesh.vertices)),
        "watertight": bool(mesh.is_watertight),
        "winding_consistent": bool(mesh.is_winding_consistent),
        "is_volume": bool(mesh.is_volume),
        "euler_number": int(mesh.euler_number) if mesh.is_watertight else None,
        "extents_mm": [round(float(x), 3) for x in extents],
        "bounds_mm": bounds,
        "volume_mm3": round(volume, 2),
        "surface_area_mm2": round(float(mesh.area), 2),
        "bed_mm": [float(x) for x in bed],
        "fits_bed_current": fits_current,
        "fits_bed_if_xy_swapped": fits_rotated_xy,
        "units_plausible": bool(2.0 <= float(extents.max()) <= 1000.0),
        "overhang": overhang,
        "thin_walls": thin,
        "thin_floors": thin_floors,
        "body_count": bodies["body_count"],
        "bodies": bodies["bodies"],
        "cavities": bodies.get("cavities", 0),
        "floating_components": bodies["floating_components"],
        "bed_contact_area_mm2": bodies["bed_contact_area_mm2"],
        "z_min_mm": bodies["z_min_mm"],
        "seated_at_z0": bodies["seated_at_z0"],
        "orientation_candidates": orientations,
        "nozzle_mm": float(nozzle_mm),
        "min_wall_mm": float(min_wall_mm),
        "winding_warning": warned_winding,
    }
    # Current-orientation baseline for comparison
    result["current_orientation"] = {
        "overhang_area_mm2": overhang["area_mm2"],
        "bed_contact_area_mm2": result["bed_contact_area_mm2"],
        "height_mm": round(float(extents[2]), 2),
        "extents_mm": [round(float(x), 2) for x in extents],
        "fits_bed": fits_current,
    }
    return result
