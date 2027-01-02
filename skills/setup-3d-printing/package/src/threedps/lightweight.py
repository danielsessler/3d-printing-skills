"""Voronoi-style geometric lightweighting (cut-outs) with stability bias.

This is *geometry* lightweighting: Voronoi cells are cut through a solid
(default along Z, so the holes are vertical and support-free for FDM), leaving
a solid border and generous struts. Slicers have no Voronoi infill pattern, so
this complements normal gyroid/cubic sparse infill rather than replacing it.

Safety bias: removal is capped, struts are at least a few nozzle lines wide,
a solid border is preserved around the footprint (including existing holes),
and cut-outs smaller than a minimum area are skipped. Always verify both the
baseline and the lightened part and prefer keeping the sturdier result unless
material/time actually improves without lowering the verdict.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from shapely import affinity
from shapely.geometry import MultiPoint, Point, Polygon, box
from shapely.ops import unary_union

from .data import normalize_cutout_shape
from .mesh import load_mesh

# Below this the estimate cannot tell a saving from its own error against a slicer.
MIN_NET_SAVING = 0.10


def _rotation_for_axis(axis: str):
    from scipy.spatial.transform import Rotation

    axis = axis.lower()
    if axis == "z":
        return np.eye(3)
    if axis == "x":
        # Map world X to new Z: rotate about Y by -90 deg.
        return Rotation.from_euler("y", -90, degrees=True).as_matrix()
    if axis == "y":
        # Map world Y to new Z: rotate about X by +90 deg.
        return Rotation.from_euler("x", 90, degrees=True).as_matrix()
    raise ValueError("axis must be x, y or z")


def _mat4(rot: np.ndarray) -> np.ndarray:
    m = np.eye(4)
    m[:3, :3] = rot
    return m


def _validate_param(name: str, value: Any, *, positive: bool = True, allow_zero: bool = False) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number") from exc
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite")
    if positive and (number < 0 or (number == 0 and not allow_zero)):
        raise ValueError(f"{name} must be {'non-negative' if allow_zero else 'positive'}")
    return number


def _footprint_2d(vertices: np.ndarray, faces: np.ndarray):
    """Projected XY footprint of the solid (union of face projections)."""
    if len(faces) <= 20000:
        polys = []
        xy = vertices[:, :2]
        for tri in faces:
            pts = xy[tri]
            # skip degenerate projected slivers
            area2 = abs(
                (pts[1, 0] - pts[0, 0]) * (pts[2, 1] - pts[0, 1])
                - (pts[2, 0] - pts[0, 0]) * (pts[1, 1] - pts[0, 1])
            )
            if area2 > 1e-9:
                polys.append(Polygon(pts))
        if polys:
            try:
                merged = unary_union(polys)
                if not merged.is_empty and merged.area > 0:
                    return merged
            except Exception:
                pass
    # Fallback for huge meshes: convex hull of projected vertices.
    return MultiPoint([tuple(p) for p in vertices[:, :2]]).convex_hull


def _polygon_parts(geom) -> list[Polygon]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom] if geom.area > 0 else []
    out: list[Polygon] = []
    for g in getattr(geom, "geoms", []):
        out.extend(_polygon_parts(g))
    return out


def _detect_symmetry_axes(footprint, cx: float, cy: float) -> list[str]:
    """Return which centre axes the footprint is symmetric about.

    'x' means mirror across the vertical centre line x=cx (left/right mirror);
    'y' means mirror across the horizontal centre line y=cy (top/bottom mirror).
    """
    axes: list[str] = []
    area = float(footprint.area)
    if area <= 0:
        return axes
    for axis in ("x", "y"):
        if axis == "x":
            reflected = affinity.scale(footprint, xfact=-1.0, yfact=1.0, origin=(cx, cy))
        else:
            reflected = affinity.scale(footprint, xfact=1.0, yfact=-1.0, origin=(cx, cy))
        try:
            diff = footprint.symmetric_difference(reflected).area / area
        except Exception:
            diff = 1.0
        if diff <= 0.02:
            axes.append(axis)
    return axes


def _mirror_points(x: float, y: float, cx: float, cy: float, axes: list[str]) -> list[tuple[float, float]]:
    pts = {(x, y)}
    if "x" in axes:
        pts |= {(2 * cx - x, y)}
    if "y" in axes:
        pts |= {(x, 2 * cy - y)}
    if "x" in axes and "y" in axes:
        pts |= {(2 * cx - x, 2 * cy - y)}
    return sorted(pts)


def _symmetric_voronoi_seeds(minx, miny, maxx, maxy, cell_mm: float, seed: int, axes: list[str]):
    width = maxx - minx
    height = maxy - miny
    nx = max(1, int(math.ceil(width / cell_mm)))
    ny = max(1, int(math.ceil(height / cell_mm)))
    dx = width / nx
    dy = height / ny
    cx = (minx + maxx) / 2.0
    cy = (miny + maxy) / 2.0
    rng = np.random.default_rng(int(seed))
    unique: dict[tuple[float, float], tuple[float, float]] = {}
    eps = 1e-7

    def add(px, py):
        key = (round(px, 3), round(py, 3))
        unique.setdefault(key, (px, py))

    for iy in range(-1, ny + 1):
        for ix in range(-1, nx + 1):
            x = minx + (ix + 0.5) * dx
            y = miny + (iy + 0.5) * dy
            interior = 0 <= ix < nx and 0 <= iy < ny
            # Fundamental domain: mirror points are generated below.
            if "x" in axes and x < cx - eps:
                continue
            if "y" in axes and y < cy - eps:
                continue
            # Draw jitter once per orbit and mirror its sign so paired seeds stay paired.
            if interior:
                jx = float(rng.uniform(-0.28, 0.28) * dx)
                jy = float(rng.uniform(-0.28, 0.28) * dy)
            else:
                jx = jy = 0.0
            if "x" in axes and abs(x - cx) < eps:
                jx = 0.0
            if "y" in axes and abs(y - cy) < eps:
                jy = 0.0
            for px, py in _mirror_points(x, y, cx, cy, axes):
                sx = 0.0 if abs(px - cx) < eps else (1.0 if px > cx else -1.0)
                sy = 0.0 if abs(py - cy) < eps else (1.0 if py > cy else -1.0)
                sxn = sx if "x" in axes else 1.0
                syn = sy if "y" in axes else 1.0
                add(px + sxn * jx, py + syn * jy)
    return list(unique.values()), dx, dy


def _voronoi_cutout_polygons(
    region,
    *,
    cell_mm: float,
    strut_mm: float,
    min_cut_area_mm2: float,
    seed: int,
    symmetry_axes: list[str] | None = None,
) -> list[Polygon]:
    symmetry_axes = symmetry_axes or []
    minx, miny, maxx, maxy = region.bounds
    width = maxx - minx
    height = maxy - miny
    if width <= 0 or height <= 0:
        return []
    seeds, dx, dy = _symmetric_voronoi_seeds(minx, miny, maxx, maxy, cell_mm, seed, symmetry_axes)
    if len(seeds) < 3:
        return []
    extend = box(minx - dx * 2, miny - dy * 2, maxx + dx * 2, maxy + dy * 2).envelope
    try:
        tess = shapely.voronoi_polygons(MultiPoint(seeds), extend_to=extend)
    except Exception:
        return []
    cells = _polygon_parts(tess)
    cutouts: list[Polygon] = []
    half_strut = strut_mm / 2.0
    for cell in cells:
        shrunk = cell.buffer(-half_strut, join_style=1)
        clipped = shrunk.intersection(region)
        for part in _polygon_parts(clipped):
            if part.area >= min_cut_area_mm2:
                cleaned = part.buffer(0)
                for p in _polygon_parts(cleaned):
                    if p.area >= min_cut_area_mm2:
                        cutouts.append(p)
    cutouts.sort(key=lambda p: (-p.area, p.centroid.y, p.centroid.x))
    return cutouts[:80]


def _regular_shape_cutouts(
    region,
    *,
    shape: str,
    cell_mm: float,
    strut_mm: float,
    min_cut_area_mm2: float,
) -> list[Polygon]:
    """Circle, square or hexagonal holes on a symmetric grid inside the region."""
    minx, miny, maxx, maxy = region.bounds
    cx = (minx + maxx) / 2.0
    cy = (miny + maxy) / 2.0
    width = maxx - minx
    height = maxy - miny
    pitch = cell_mm
    n = int(math.ceil(max(width, height) / pitch)) + 2
    holes: list[Polygon] = []

    def keep(poly: Polygon) -> None:
        if poly.area >= min_cut_area_mm2 and region.contains(poly):
            holes.append(poly)

    if shape == "circle":
        radius = (pitch - strut_mm) / 2.0
        if radius <= 0:
            return []
        for j in range(-n, n + 1):
            y = cy + j * pitch
            for i in range(-n, n + 1):
                x = cx + i * pitch
                keep(Point(x, y).buffer(radius, quad_segs=32))
    elif shape == "square":
        side = pitch - strut_mm
        if side <= 0:
            return []
        half = side / 2.0
        for j in range(-n, n + 1):
            y = cy + j * pitch
            for i in range(-n, n + 1):
                x = cx + i * pitch
                keep(box(x - half, y - half, x + half, y + half))
    elif shape == "hexagon":
        circum = (pitch - strut_mm) / math.sqrt(3.0)
        if circum <= 0:
            return []
        row_h = pitch * math.sqrt(3.0) / 2.0
        for j in range(-n, n + 1):
            y = cy + j * row_h
            offset = 0.5 if (j % 2) else 0.0
            for i in range(-n - 1, n + 2):
                x = cx + (i + offset) * pitch
                angles = [math.radians(30 + 60 * k) for k in range(6)]
                pts = [(x + circum * math.cos(a), y + circum * math.sin(a)) for a in angles]
                keep(Polygon(pts))
    else:
        raise ValueError("shape must be organic, hexagon, circle or square")
    holes.sort(key=lambda p: (-p.area, p.centroid.y, p.centroid.x))
    return holes[:120]


def _order_for_distribution(polys: list[Polygon]) -> list[Polygon]:
    """Order cutouts so adding a prefix spreads holes across the part."""
    ordered = sorted(polys, key=lambda p: (round(p.centroid.y, 3), round(p.centroid.x, 3)))
    return ordered[::2] + ordered[1::2]


def _group_symmetry_orbits(
    polys: list[Polygon],
    cx: float,
    cy: float,
    axes: list[str],
    tol_mm: float,
) -> list[list[Polygon]]:
    """Group cutouts into mirror orbits so whole orbits can be added/removed."""
    if not axes:
        return [[p] for p in _order_for_distribution(polys)]
    remaining = set(range(len(polys)))
    orbits: list[list[Polygon]] = []
    order = sorted(range(len(polys)), key=lambda i: (round(polys[i].centroid.y, 3), round(polys[i].centroid.x, 3)))
    for idx in order:
        if idx not in remaining:
            continue
        p = polys[idx]
        px, py = p.centroid.x, p.centroid.y
        group_ids = [idx]
        remaining.discard(idx)
        for tx, ty in _mirror_points(px, py, cx, cy, axes):
            if abs(tx - px) < 1e-6 and abs(ty - py) < 1e-6:
                continue
            best = None
            best_d = None
            for j in remaining:
                q = polys[j]
                d = math.hypot(q.centroid.x - tx, q.centroid.y - ty)
                if d <= tol_mm and (best_d is None or d < best_d):
                    best, best_d = j, d
            if best is not None:
                group_ids.append(best)
                remaining.discard(best)
        orbits.append([polys[j] for j in group_ids])
    orbit_sorted = sorted(
        orbits,
        key=lambda grp: (
            round(sum(p.centroid.y for p in grp) / len(grp), 3),
            round(sum(p.centroid.x for p in grp) / len(grp), 3),
        ),
    )
    return orbit_sorted[::2] + orbit_sorted[1::2]


def _apply_cutouts(mesh, polys: list[Polygon], z_min: float, z_max: float):
    import trimesh

    height = (z_max - z_min) + 2.0
    prisms = []
    for poly in polys:
        # extrude_polygon expects a shapely polygon or GeoJSON-like mapping
        mesh_poly = trimesh.creation.extrude_polygon(poly, height=height)
        mesh_poly.apply_translation([0.0, 0.0, z_min - 1.0])
        prisms.append(mesh_poly)
    if not prisms:
        return mesh
    if len(prisms) == 1:
        cutter = prisms[0]
    else:
        cutter = trimesh.boolean.union(prisms, engine="manifold")
    result = trimesh.boolean.difference([mesh, cutter], engine="manifold")
    if result is None or len(getattr(result, "faces", [])) == 0:
        raise ValueError("Voronoi cut-out boolean produced an empty mesh")
    return result


def _printed_grams(mesh, perimeters: int, infill_pct: float, nozzle_mm: float, material: str) -> float:
    from .mesh import flat_area
    from .rules import estimate_material

    metrics = {"volume_mm3": abs(float(mesh.volume)), "surface_area_mm2": float(mesh.area), "flat_area_mm2": flat_area(mesh)}
    return estimate_material(metrics, material, nozzle_mm=nozzle_mm, perimeters=perimeters, infill_pct=infill_pct)["part_g"]


def voronoi_lighten(
    mesh_or_path,
    out_path: str | Path,
    *,
    axis: str = "z",
    target_reduction: float = 0.25,
    max_reduction: float = 0.35,
    strut_mm: float = 2.4,
    margin_mm: float = 3.0,
    cell_mm: float = 12.0,
    seed: int = 0,
    min_cut_area_mm2: float = 8.0,
    symmetry: str = "auto",
    shape: str = "organic",
    style: str = "auto",
    perimeters: int = 3,
    infill_pct: float = 15.0,
    nozzle_mm: float = 0.4,
    material: str = "pla",
    allow_no_saving: bool = False,
) -> dict[str, Any]:
    """Cut openings into a closed mesh, bounded for stability.

    shape: organic (Voronoi cells), hexagon, circle or square.
    symmetry: 'auto' mirrors seeds/cutouts across whichever centre axes the
    footprint is symmetric about; 'xy'/'x'/'y' forces axes, 'none' disables.
    style:
      - 'cells': isolated cut-outs (default for target <= 0.35);
      - 'skeleton': an organic rib network (all cells cut, leaving thick struts
        and a solid border) — looks like topology-optimised skeletal brackets
        for larger reductions; heuristic, NOT FEA topology optimisation;
      - 'auto': cells for target <= 0.35, skeleton above that.
    perimeters/infill_pct/nozzle_mm: print settings for the net-saving estimate.
    Each opening removes sparse infill but adds full-density walls, so without a
    clear net saving the solid part is written unchanged unless allow_no_saving.
    """
    target = _validate_param("target_reduction", target_reduction)
    hard_max = _validate_param("max_reduction", max_reduction)
    strut = _validate_param("strut_mm", strut_mm)
    margin = _validate_param("margin_mm", margin_mm, allow_zero=True)
    cell = _validate_param("cell_mm", cell_mm)
    min_area = _validate_param("min_cut_area_mm2", min_cut_area_mm2)
    axis_low = str(axis).strip().lower()
    if axis_low not in {"x", "y", "z"}:
        raise ValueError("axis must be x, y or z")
    sym_req = str(symmetry or "auto").strip().lower()
    if sym_req not in {"auto", "xy", "x", "y", "none"}:
        raise ValueError("symmetry must be one of auto, xy, x, y, none")
    style_req = str(style or "auto").strip().lower()
    if style_req not in {"auto", "cells", "skeleton"}:
        raise ValueError("style must be one of auto, cells, skeleton")
    try:
        shape_norm = normalize_cutout_shape(shape)
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    if target > hard_max:
        raise ValueError("target_reduction cannot exceed max_reduction")
    if hard_max > 0.75:
        raise ValueError("max_reduction is capped at 0.75 to protect stability")
    if cell <= strut:
        raise ValueError("cell_mm must be larger than strut_mm so holes can form")
    resolved_style = ("skeleton" if target > 0.35 else "cells") if style_req == "auto" else style_req
    out = Path(out_path)
    if isinstance(mesh_or_path, (str, Path)):
        in_path = Path(mesh_or_path)
        if out.resolve() == in_path.resolve():
            raise ValueError("Output path must differ from input STL")
    if out.suffix.lower() not in {".stl", ".obj", ".ply", ".3mf"}:
        raise ValueError(f"Unsupported output format {out.suffix!r}; use .stl, .obj, .ply or .3mf")
    if out.exists() and out.is_dir():
        raise ValueError(f"Output path is a directory: {out}")

    base_mesh = load_mesh(mesh_or_path) if isinstance(mesh_or_path, (str, Path)) else mesh_or_path
    if not base_mesh.is_watertight or not base_mesh.is_volume:
        raise ValueError("Input mesh must be a watertight closed solid before lightweighting")

    baseline_volume = float(abs(base_mesh.volume))
    rot = _rotation_for_axis(axis_low)
    inv = rot.T
    mesh = base_mesh.copy()
    mesh.apply_transform(_mat4(rot))

    verts = np.asarray(mesh.vertices, dtype=float)
    faces = np.asarray(mesh.faces, dtype=int)
    z_min = float(verts[:, 2].min())
    z_max = float(verts[:, 2].max())
    footprint = _footprint_2d(verts, faces)
    region = footprint.buffer(-margin)
    fminx, fminy, fmaxx, fmaxy = footprint.bounds
    center_x = (fminx + fmaxx) / 2.0
    center_y = (fminy + fmaxy) / 2.0
    detected_axes = _detect_symmetry_axes(footprint, center_x, center_y)
    if sym_req == "auto":
        active_axes = detected_axes
    elif sym_req == "none":
        active_axes = []
    elif sym_req == "xy":
        active_axes = ["x", "y"]
    else:
        active_axes = [sym_req]
    warnings = [
        "Geometric cellular/skeletal cut-outs reduce strength in ways not captured by printability checks; keep clear of load paths, fits, threads, bosses and sealing faces, and physically test structural parts.",
        "Slicers have no Voronoi infill pattern; this tool cuts geometry. Gyroid/cubic sparse infill still applies. Compare baseline vs lightened verification and keep the sturdier result unless material/time genuinely improves without lowering the verdict.",
    ]
    if resolved_style == "skeleton":
        warnings.append(
            "Skeleton style leaves a heuristic organic rib network (all cells opened) — it resembles topology-optimised brackets but is NOT load-case/FEA topology optimisation. Use thicker struts, keep load paths and anchors solid, and physically load-test structural parts."
        )
    if resolved_style == "skeleton" and strut < 2.4:
        warnings.append("Struts thinner than 2.4 mm are fragile for skeletal lightweighting; prefer >= 3.2 mm where possible.")
    info: dict[str, Any] = {
        "input": str(Path(mesh_or_path).resolve()) if isinstance(mesh_or_path, (str, Path)) else None,
        "output": str(out.resolve()),
        "axis": axis_low,
        "cutout_shape": shape_norm,
        "style_requested": style_req,
        "style": resolved_style,
        "baseline_volume_mm3": round(baseline_volume, 2),
        "target_reduction": target,
        "max_reduction": hard_max,
        "strut_mm": strut,
        "strut_mm_requested": strut,
        "margin_mm": margin,
        "cell_mm": cell,
        "seed": int(seed),
        "symmetry_requested": sym_req,
        "symmetry_detected_axes": detected_axes,
        "symmetry_axes": active_axes,
        "warnings": warnings,
    }
    if region.is_empty or region.area <= 0:
        result_mesh = base_mesh.copy()
        out.parent.mkdir(parents=True, exist_ok=True)
        result_mesh.export(str(out))
        info.update(
            {
                "lightened_volume_mm3": round(baseline_volume, 2),
                "removed_fraction": 0.0,
                "removed_volume_mm3": 0.0,
                "cutouts_available": 0,
                "cutouts_applied": 0,
                "watertight": True,
                "reason": "No safe cut-out region: the part footprint is too narrow for the requested margin.",
            }
        )
        return info

    def generate_cutouts(strut_value: float) -> list[Polygon]:
        if shape_norm == "organic":
            return _voronoi_cutout_polygons(
                region,
                cell_mm=cell,
                strut_mm=strut_value,
                min_cut_area_mm2=min_area,
                seed=seed,
                symmetry_axes=active_axes,
            )
        return _regular_shape_cutouts(
            region,
            shape=shape_norm,
            cell_mm=cell,
            strut_mm=strut_value,
            min_cut_area_mm2=min_area,
        )

    chosen_polys: list[Polygon] = []
    chosen_mesh = None
    chosen_vol = baseline_volume
    extra_info: dict[str, Any] = {}

    if resolved_style == "skeleton":
        trials: dict[float, tuple[Any, float, bool, list[Polygon], float, float]] = {}

        def sk_trial(strut_value: float):
            key = round(float(strut_value), 3)
            if key in trials:
                return trials[key]
            polys = generate_cutouts(key)
            if not polys:
                trials[key] = (mesh.copy(), baseline_volume, True, [], 0.0, key)
                return trials[key]
            try:
                cand = _apply_cutouts(mesh, polys, z_min, z_max)
                vol = float(abs(cand.volume)) if cand.is_watertight else baseline_volume
                ok = bool(cand.is_watertight and cand.is_volume and vol > 0)
                red = max(0.0, 1.0 - vol / baseline_volume) if ok else 0.0
                trials[key] = (cand, vol, ok, polys, red, key)
            except Exception:  # noqa: BLE001
                trials[key] = (mesh.copy(), baseline_volume, False, [], 0.0, key)
            return trials[key]

        res0 = sk_trial(strut)
        selected = None
        if not res0[2]:
            selected = None
        elif res0[4] <= hard_max + 1e-9:
            selected = res0
            if res0[4] < target - 1e-9:
                extra_info["target_not_reached"] = True
                extra_info["reason"] = (
                    f"Skeleton style removed {res0[4] * 100:.1f}% at the requested strut/seed settings "
                    f"(below target {target * 100:.1f}%); make cells larger or struts thinner to remove more, "
                    "or accept the sturdier result."
                )
        else:
            # Too much removed at the requested strut: thicken struts until the cap is met.
            lo = strut
            hi = min(cell * 0.95, max(strut * 1.25, cell * 0.9))
            res_hi = sk_trial(hi)
            for _ in range(4):
                if res_hi[2] and res_hi[4] <= hard_max + 1e-9:
                    break
                if hi >= cell * 0.94:
                    break
                hi = min(cell * 0.95, hi * 1.2)
                res_hi = sk_trial(hi)
            if res_hi[2] and res_hi[4] <= hard_max + 1e-9:
                best = res_hi
                for _ in range(8):
                    mid = (lo + hi) / 2.0
                    res_mid = sk_trial(mid)
                    if not res_mid[2]:
                        lo = mid
                        continue
                    if res_mid[4] > hard_max + 1e-9:
                        lo = mid
                    else:
                        if res_mid[4] > best[4] + 1e-9:
                            best = res_mid
                        hi = mid
                selected = best
                if selected[4] < target - 1e-9:
                    extra_info["target_not_reached"] = True
            else:
                selected = None
        if selected is not None and selected[3]:
            chosen_mesh, chosen_vol, _ok, chosen_polys, _red, used_strut = selected
            info["strut_mm"] = round(float(used_strut), 3)
            if abs(float(used_strut) - strut) > 1e-6:
                info["strut_adjusted_for_cap"] = True
            extra_info["cutout_groups_available"] = 1
            extra_info["cutout_groups_applied"] = 1
        else:
            chosen_mesh = None
            chosen_polys = []
            chosen_vol = baseline_volume
            extra_info["cutout_groups_available"] = 0
            extra_info["cutout_groups_applied"] = 0
            if "reason" not in extra_info:
                extra_info["reason"] = (
                    "Skeleton style could not meet the removal cap safely at these settings; try thicker struts or fewer/smaller cells."
                )
        applied = len(chosen_polys)
    else:
        cutouts = generate_cutouts(strut)
        if not cutouts:
            result_mesh = base_mesh.copy()
            out.parent.mkdir(parents=True, exist_ok=True)
            result_mesh.export(str(out))
            info.update(
                {
                    "lightened_volume_mm3": round(baseline_volume, 2),
                    "removed_fraction": 0.0,
                    "removed_volume_mm3": 0.0,
                    "cutouts_available": 0,
                    "cutouts_applied": 0,
                    "watertight": True,
                    "reason": f"No {shape_norm} cut-out fits inside the safe region at these cell/strut/margin settings.",
                }
            )
            return info

        # Keep mirror-related cutouts in the same orbit so every accepted subset
        # stays symmetric when the footprint allows it.
        orbits = _group_symmetry_orbits(
            cutouts,
            center_x,
            center_y,
            active_axes,
            tol_mm=max(0.75, min(cell * 0.2, 2.0)),
        )
        n = len(orbits)
        cache: dict[int, tuple[Any, float, bool]] = {}

        def subset_for(k: int) -> list[Polygon]:
            return [p for grp in orbits[:k] for p in grp]

        def trial(k: int):
            if k in cache:
                return cache[k]
            if k <= 0:
                cache[k] = (mesh.copy(), baseline_volume, True)
                return cache[k]
            subset = subset_for(k)
            try:
                cand = _apply_cutouts(mesh, subset, z_min, z_max)
                vol = float(abs(cand.volume)) if cand.is_watertight else baseline_volume
                ok = bool(cand.is_watertight and cand.is_volume and vol > 0)
                cache[k] = (cand, vol, ok)
            except Exception:  # noqa: BLE001 - fall back to trying fewer
                cache[k] = (mesh.copy(), baseline_volume, False)
            return cache[k]

        def reduction_at(k: int) -> float | None:
            cand, vol, ok = trial(k)
            if not ok:
                return None
            return max(0.0, 1.0 - vol / baseline_volume)

        # Binary search for the smallest k that reaches target within max cap;
        # otherwise use the largest safe k (as much removal as fits).
        lo, hi = 0, n
        max_safe_k = 0
        k_target: int | None = None
        while lo <= hi:
            mid = (lo + hi) // 2
            red = reduction_at(mid)
            if red is None:
                hi = mid - 1
                continue
            if red <= hard_max + 1e-9:
                max_safe_k = mid
                lo = mid + 1
                if red >= target - 1e-9 and k_target is None:
                    k_target = mid
            else:
                hi = mid - 1
        chosen_k = max_safe_k
        if k_target is not None and k_target <= max_safe_k:
            lo2, hi2 = 1, k_target
            while lo2 < hi2:
                mid = (lo2 + hi2) // 2
                red = reduction_at(mid)
                if red is not None and target - 1e-9 <= red <= hard_max + 1e-9:
                    hi2 = mid
                else:
                    lo2 = mid + 1
            red_here = reduction_at(hi2)
            if red_here is not None and target - 1e-9 <= red_here <= hard_max + 1e-9:
                chosen_k = hi2
        chosen_ok_mesh, chosen_vol, chosen_ok = trial(chosen_k)
        if chosen_ok and chosen_k > 0:
            chosen_mesh = chosen_ok_mesh
            chosen_polys = subset_for(chosen_k)
            extra_info["cutouts_available"] = len(cutouts)
            extra_info["cutout_groups_available"] = n
            extra_info["cutout_groups_applied"] = chosen_k
        else:
            chosen_mesh = None
            chosen_polys = []
            chosen_vol = baseline_volume
            extra_info["cutouts_available"] = len(cutouts)
            extra_info["cutout_groups_available"] = n
            extra_info["cutout_groups_applied"] = 0
        applied = len(chosen_polys)

    if chosen_mesh is not None and applied:
        before_g, after_g = (_printed_grams(m, perimeters, infill_pct, nozzle_mm, material) for m in (mesh, chosen_mesh))
        saving = 1.0 - after_g / before_g if before_g else 0.0
        info["estimated_print"] = {
            "baseline_g": before_g,
            "lightened_g": after_g,
            "saving_fraction": round(saving, 3),
            "perimeters": perimeters,
            "infill_pct": infill_pct,
        }
        if saving < MIN_NET_SAVING:
            verdict = (
                f"No clear material saving: about {before_g:g} g solid and {after_g:g} g with cut-outs, "
                "because the new hole walls replace sparse infill."
            )
            if allow_no_saving:
                warnings.append(verdict)
            else:
                applied = 0
                extra_info["reason"] = f"{verdict} The solid part was kept; try a thinner plate or a pocket instead."

    if chosen_mesh is None or applied == 0:
        result_mesh = base_mesh.copy()
        applied = 0
        chosen_vol = baseline_volume
        chosen_polys = []
    else:
        result_mesh = chosen_mesh.copy()
        result_mesh.apply_transform(_mat4(inv))

    out.parent.mkdir(parents=True, exist_ok=True)
    result_mesh.export(str(out))
    removed = max(0.0, baseline_volume - chosen_vol)
    info.update(
        {
            "lightened_volume_mm3": round(chosen_vol, 2),
            "removed_volume_mm3": round(removed, 2),
            "removed_fraction": round(removed / baseline_volume, 4) if baseline_volume > 0 else 0.0,
            "cutouts_available": extra_info.get("cutouts_available", len(chosen_polys)),
            "cutouts_applied": applied,
            "cutout_centroids": [
                {
                    "u": round(float(p.centroid.x), 2),
                    "v": round(float(p.centroid.y), 2),
                    "area_mm2": round(float(p.area), 2),
                }
                for p in chosen_polys
            ],
            "watertight": bool(result_mesh.is_watertight and result_mesh.is_volume),
        }
    )
    if "cutout_groups_available" in extra_info:
        info["cutout_groups_available"] = extra_info["cutout_groups_available"]
    if "cutout_groups_applied" in extra_info:
        info["cutout_groups_applied"] = extra_info["cutout_groups_applied"]
    if "reason" in extra_info:
        info["reason"] = extra_info["reason"]
    if "target_not_reached" in extra_info:
        info["target_not_reached"] = extra_info["target_not_reached"]
    if applied == 0 and "reason" not in info:
        info["reason"] = "No cut-out subset met the stability constraints at these settings."
    return info


def lighten_stl(input_stl: str | Path, output_stl: str | Path, **kwargs: Any) -> dict[str, Any]:
    """Convenience alias for use inside parametric part scripts."""
    return voronoi_lighten(input_stl, output_stl, **kwargs)
