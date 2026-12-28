"""Test-coupon generator, cost estimate and calibration recording."""

from __future__ import annotations

import copy
import json
import math
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from .paths import prepare_output_dir

_ALLOWED_SUFFIXES = {".stl", ".obj", ".ply", ".3mf"}
_FIT_KINDS = {"press", "snug", "removable", "sliding", "rotating"}


def _build_coupon(include_overhangs: bool = True):
    """Build the coupon mesh and its feature legend in memory."""
    import trimesh
    from shapely.geometry import Polygon

    def T(x, y, z):
        return trimesh.transformations.translation_matrix([x, y, z])

    base_l, base_w, base_h = 100.0, 76.0, 3.0
    solids = [
        trimesh.creation.box(extents=(base_l, base_w, base_h), transform=T(base_l / 2, base_w / 2, base_h / 2))
    ]

    hole_diameters = [3.0, 3.2, 3.4, 3.6, 4.0]
    hole_positions = []
    for i, d in enumerate(hole_diameters):
        x = 10.0 + i * 10.0
        y = 12.0
        hole_positions.append({"x": x, "y": y, "diameter_mm": d})
    wall_thicknesses = [0.8, 1.2, 1.6, 2.0, 2.4]
    tab_positions = []
    for i, t in enumerate(wall_thicknesses):
        x = 10.0 + i * 13.0
        y0 = 42.0
        tab_positions.append({"x": x, "y": y0 + 4.0, "thickness_mm": t})
        solids.append(
            trimesh.creation.box(extents=(t, 8.0, 14.0), transform=T(x, y0 + 4.0, base_h - 0.2 + 7.0))
        )

    bridge = {"span_mm": 8.0, "post_x": [80.0, 94.0], "y": 14.0}
    for px in bridge["post_x"]:
        solids.append(trimesh.creation.box(extents=(6.0, 8.0, 15.0), transform=T(px, bridge["y"], base_h - 0.2 + 7.5)))
    solids.append(trimesh.creation.box(extents=(20.0, 8.0, 3.7), transform=T(87.0, bridge["y"], base_h - 0.2 + 15.0 - 3.7 / 2.0)))

    overhang_fins = []
    if include_overhangs:
        L = 10.0
        fin_y0 = 25.0
        thickness_y = 8.0
        for i, angle in enumerate([30.0, 45.0, 60.0, 70.0]):
            x0 = 12.0 + i * 16.0
            H = L / math.tan(math.radians(angle))
            solids.append(
                trimesh.creation.box(
                    extents=(4.0, thickness_y, H + 0.3),
                    transform=T(x0 - 2.0, fin_y0 + thickness_y / 2.0, 2.7 + (H + 0.3) / 2.0),
                )
            )
            poly = Polygon([(x0, base_h), (x0, base_h + H), (x0 + L, base_h + H)])
            wedge = trimesh.creation.extrude_polygon(poly, height=thickness_y)
            rot = trimesh.transformations.rotation_matrix(math.pi / 2.0, [1, 0, 0])
            wedge.apply_transform(rot)
            wedge.apply_translation([0.0, fin_y0 + thickness_y, 0.0])
            solids.append(wedge)
            overhang_fins.append({"angle_deg": angle, "x0": x0, "tip_x": x0 + L, "height_mm": round(H + base_h, 2)})

    # Loose peg, printed beside the plate, that is tried in each fit socket.
    peg = {"diameter_mm": 8.0, "height_mm": 14.0, "x": 108.0, "y": 67.0}
    solids.append(
        trimesh.creation.cylinder(
            radius=peg["diameter_mm"] / 2.0, height=peg["height_mm"], sections=96, transform=T(peg["x"], peg["y"], peg["height_mm"] / 2.0)
        )
    )
    fit_sockets = [
        {"x": 9.0 + i * 13.0, "y": 67.0, "clearance_mm": gap} for i, gap in enumerate([0.0, 0.05, 0.1, 0.15, 0.2, 0.3, 0.4])
    ]

    coupon = trimesh.boolean.union(solids, engine="manifold")
    cutters = []
    for hp in hole_positions:
        cutters.append(
            trimesh.creation.cylinder(
                radius=hp["diameter_mm"] / 2.0,
                height=20.0,
                sections=64,
                transform=T(hp["x"], hp["y"], base_h / 2.0),
            )
        )
    for socket in fit_sockets:
        cutters.append(
            trimesh.creation.cylinder(
                radius=peg["diameter_mm"] / 2.0 + socket["clearance_mm"],
                height=20.0,
                sections=96,
                transform=T(socket["x"], socket["y"], base_h / 2.0),
            )
        )
    if cutters:
        coupon = trimesh.boolean.difference([coupon] + cutters, engine="manifold")
    coupon.apply_translation([0.0, 0.0, -float(coupon.vertices[:, 2].min())])
    meta = {
        "clearance_holes": hole_positions,
        "wall_tabs": tab_positions,
        "bridge": bridge,
        "overhang_fins": overhang_fins,
        "fit_peg": peg,
        "fit_sockets": fit_sockets,
    }
    return coupon, meta


def generate_coupon(out_path: str | Path, *, include_overhangs: bool = True, legend: bool = True) -> dict[str, Any]:
    """Generate a small calibration coupon STL (112 × 76 × ~20 mm).

    Features:
      * 5 clearance holes (3.0, 3.2, 3.4, 3.6, 4.0 mm) for M3-style clearance checks
      * loose 8 mm peg and 7 sockets with 0–0.4 mm per-side clearance for fit checks
      * 5 wall-thickness tabs (0.8, 1.2, 1.6, 2.0, 2.4 mm) standing on the plate
      * 8 mm bridge between two posts
      * 4 overhang fins with undersides at 30°, 45°, 60°, 70° from vertical
    """
    out = Path(out_path)
    if out.suffix.lower() not in _ALLOWED_SUFFIXES:
        raise ValueError(f"Unsupported coupon output format {out.suffix!r}; use one of {sorted(_ALLOWED_SUFFIXES)}")
    if out.exists() and out.is_dir():
        raise ValueError(f"Coupon output path is a directory: {out}")
    coupon, meta = _build_coupon(include_overhangs)
    prepare_output_dir(out.parent)
    coupon.export(str(out))
    info = {
        "file": str(out.resolve()),
        "size_mm": [round(float(x), 2) for x in coupon.extents],
        "watertight": bool(coupon.is_watertight),
        "triangles": int(len(coupon.faces)),
        **meta,
        "instructions": [
            "Print with the intended printer/nozzle/material/process (no supports for the coupon).",
            "Try the loose peg, top end first, in each socket from the top (per-side clearance left to right: 0, 0.05, 0.1, 0.15, 0.2, 0.3, 0.4 mm). For each fit kind you need, note the socket that feels right.",
            "Measure the printed clearance-hole diameters with calipers and subtract nominal to estimate diametral shrinkage/clearance.",
            "Check which wall tab is the thinnest that still prints solid; check the bridge underside sag.",
            "Look at the overhang fins: record the steepest angle that prints cleanly (largest angle_deg still acceptable).",
            "Record the chosen socket's clearance for that material: 3dps calibrate record --material petg --clearance-kind snug --clearance-mm 0.15",
        ],
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    if legend:
        sidecar = out.with_suffix(".json")
        sidecar.write_text(json.dumps(info, indent=2) + "\n")
        info["sidecar"] = str(sidecar)
    return info


@lru_cache(maxsize=32)
def _coupon_estimate_cached(material_key: str, nozzle_mm: float, perimeters: int, infill_pct: float) -> dict[str, Any]:
    from .mesh import analyze_mesh
    from .rules import estimate_material

    coupon, _ = _build_coupon(include_overhangs=True)
    metrics = analyze_mesh(coupon, overhang_limit_deg=45, nozzle_mm=nozzle_mm, min_wall_mm=max(nozzle_mm, 0.4), bed_mm=[300, 300, 300])
    # Coupons are printed without supports (the overhang fins are test features).
    if isinstance(metrics.get("overhang"), dict):
        metrics["overhang"]["estimated_support_volume_mm3"] = 0.0
    est = estimate_material(
        metrics,
        material_key,
        nozzle_mm=nozzle_mm,
        perimeters=perimeters,
        infill_pct=infill_pct,
        quantity=1,
        coupon_requested=False,
    )
    est["note"] = "Heuristic estimate of the generated coupon printed without supports; slice the coupon for measured grams."
    est["coupon_g"] = est["total_g"]
    return est


def estimate_coupon_material(
    material_key: str,
    *,
    nozzle_mm: float = 0.4,
    perimeters: int = 2,
    infill_pct: float = 15.0,
) -> dict[str, Any]:
    """Heuristic material/time estimate for printing the generated coupon (no supports)."""
    return copy.deepcopy(_coupon_estimate_cached(material_key, float(nozzle_mm), int(perimeters), float(infill_pct)))


def _finite(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number") from exc
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite")
    return number


def record_calibration(
    config: dict[str, Any],
    *,
    clearance_kind: str | None = None,
    measured_mm: float | None = None,
    shrinkage_pct: float | None = None,
    max_overhang_deg: float | None = None,
    flow_multiplier: float | None = None,
    notes: str | None = None,
    material: str | None = None,
    use_case: str | None = None,
    nozzle_mm: float | None = None,
) -> dict[str, Any]:
    """Validate and add a calibration measurement to a copy of the config dict.

    Values belong to one material and nozzle, defaulting to the workshop's own.
    Without any known material they are shared by all materials.
    """
    from . import paths as pths
    from .brief import calibration_key
    from .data import normalize_material_key

    provided = any(
        v is not None
        for v in (clearance_kind, measured_mm, shrinkage_pct, max_overhang_deg, flow_multiplier)
    )
    if not provided:
        raise ValueError(
            "No calibration values given; pass --clearance-kind + --measured-mm, --shrinkage-pct, --max-overhang-deg or --flow-multiplier."
        )
    if (clearance_kind is None) != (measured_mm is None):
        raise ValueError("--clearance-kind and --measured-mm must be provided together")
    if clearance_kind is not None:
        kind = str(clearance_kind).strip().lower()
        if kind not in _FIT_KINDS:
            raise ValueError(f"clearance kind must be one of {sorted(_FIT_KINDS)}")
        measured = _finite(measured_mm, "measured_mm")
        if measured < 0:
            raise ValueError("measured_mm cannot be negative")
    else:
        kind = None
        measured = None
    shrink = None
    if shrinkage_pct is not None:
        shrink = _finite(shrinkage_pct, "shrinkage_pct")
        if not (0 <= shrink <= 100):
            raise ValueError("shrinkage_pct must be in [0, 100]")
    overhang = None
    if max_overhang_deg is not None:
        overhang = _finite(max_overhang_deg, "max_overhang_deg")
        if not (0 < overhang <= 90):
            raise ValueError("max_overhang_deg must be in (0, 90]")
    flow = None
    if flow_multiplier is not None:
        flow = _finite(flow_multiplier, "flow_multiplier")
        if flow <= 0:
            raise ValueError("flow_multiplier must be positive")
    if notes is not None and not isinstance(notes, str):
        raise ValueError("notes must be a string")
    material_key = normalize_material_key(material)
    if nozzle_mm is not None:
        nozzle_mm = _finite(nozzle_mm, "nozzle_mm")
        if nozzle_mm <= 0:
            raise ValueError("nozzle_mm must be positive")
    if use_case is not None and not isinstance(use_case, str):
        raise ValueError("use_case must be a string")

    config = pths.copy_config(config)
    cal = config.setdefault("calibration", {})
    cal.setdefault("clearance_mm", {})
    cal.setdefault("measurements", [])
    if material_key is None:
        material_key = normalize_material_key((config.get("defaults") or {}).get("material"))
    profile = None
    target = cal
    if material_key:
        nozzle = nozzle_mm or (config.get("printer") or {}).get("nozzle_mm") or 0.4
        profile = calibration_key(material_key, nozzle)
        target = cal.setdefault("profiles", {}).setdefault(profile, {})
    if kind and measured is not None:
        target.setdefault("clearance_mm", {})[kind] = measured
    if shrink is not None:
        target["shrinkage_pct"] = shrink
    if overhang is not None:
        target["max_overhang_deg"] = overhang
    if flow is not None:
        target["flow_multiplier"] = flow
    record = {
        "at": datetime.now(timezone.utc).isoformat(),
        "clearance_kind": kind,
        "measured_mm": measured,
        "shrinkage_pct": shrink,
        "max_overhang_deg": overhang,
        "flow_multiplier": flow,
        "notes": notes,
        "material": material_key,
        "profile": profile,
        "use_case": use_case,
    }
    cal["measurements"].append(record)
    return config
