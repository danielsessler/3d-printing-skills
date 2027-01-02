"""Write a problem for the optional topology optimizer `topopt` (chartergroup/topopt, MIT).

The optimizer is a separate program with its own environment. This module only prepares its
input from shapes of a part script and never installs or starts it.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

from .data import material_info, normalize_material_key

# Stiffness of printed plastic across and along the layers together, MPa. Heuristic: it changes
# the calculated bending, hardly the shape. TPU bends too far for this kind of calculation.
STIFFNESS_MPA = {"pla": 2300.0, "petg": 1300.0, "abs": 1700.0, "asa": 1700.0, "pa": 1200.0, "pc": 1900.0}
GRAVITY = 9.81
# Active voxels at which the optimizer needs minutes and 1 to 2 GB, and its own upper limit.
_COMFORTABLE, _LIMIT = 40_000, 100_000
# A plate needs this many voxels across for a usable stiffness, by topopt's own check.
_VOXELS_ACROSS = 2.8


def _vector(value: Any, name: str) -> list[float]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError(f"{name} must be a force [x, y, z] in newtons")
    out = [float(v) for v in value]
    if not all(math.isfinite(v) for v in out) or not any(out):
        raise ValueError(f"{name} must be finite and not zero")
    return out


def export_topopt(
    folder: str | Path,
    design: Any,
    *,
    fixed: dict[str, Any],
    loads: dict[str, Any],
    cases: dict[str, dict[str, Any]],
    keep_out: dict[str, Any] | None = None,
    material: str = "petg",
    fraction: float = 0.3,
    voxel_mm: float | None = None,
    iterations: int = 80,
) -> dict[str, Any]:
    """Save the regions as STL files and the problem as problem.yaml.

    design    the space that the part may fill, usually much bigger than the finished part
    fixed     name -> solid that stays and does not move, such as the plate at the wall
    loads     name -> solid that stays and carries a force, such as the seat of a hook
    cases     name -> {load name: [Fx, Fy, Fz] in newtons}, one entry per way it is loaded
    keep_out  name -> space that stays empty: screws with their screwdriver, the object
    fraction  share of the free space that may be filled

    All shapes share one position: the one in which the part is used, with Z up, so that
    weights pull down. Turn the finished part for printing afterwards.
    """
    import trimesh

    from .fits import _overlap_mm3, _solid
    from .helpers import as_mesh

    key = normalize_material_key(material)
    if key not in STIFFNESS_MPA:
        raise ValueError(f"No stiffness is known for {material!r}; choose one of {', '.join(STIFFNESS_MPA)}")
    if not 0.05 <= fraction <= 0.9:
        raise ValueError("fraction must be between 0.05 and 0.9")
    if iterations < 66:
        raise ValueError("iterations must be at least 66, or the shape does not become clear")
    if not fixed or not loads or not cases:
        raise ValueError("fixed, loads and cases each need at least one entry")
    keep_out = keep_out or {}
    names = ["design", *fixed, *loads, *keep_out]
    if len({n.lower() for n in names}) != len(names) or any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", n) for n in names):
        raise ValueError("Every region needs its own name made of letters, digits and _")
    forces: dict[str, list[tuple[str, list[float]]]] = {}
    for case, entries in cases.items():
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", case) or not entries:
            raise ValueError(f"Load case {case!r} needs a name made of letters, digits and _, and at least one force")
        for region in entries:
            if region not in loads:
                raise ValueError(f"Load case {case} uses {region!r}, which is not in loads: {', '.join(loads)}")
        forces[case] = [(region, _vector(force, f"{case}.{region}")) for region, force in entries.items()]
    unused = [n for n in loads if not any(n == region for entries in forces.values() for region, _ in entries)]
    if unused:
        raise ValueError(f"No load case uses {', '.join(unused)}")

    shapes = {"design": design, **fixed, **loads, **keep_out}
    meshes: dict[str, trimesh.Trimesh] = {name: as_mesh(shape) for name, shape in shapes.items()}
    solids = {name: _solid(mesh, name) for name, mesh in meshes.items()}
    for name in (*fixed, *loads):
        if float(solids["design"].min_gap(solids[name], 1.0)) > 0.01:
            raise ValueError(f"{name} does not touch the design space, so no plastic could reach it")
        for empty in keep_out:
            if _overlap_mm3(solids[name], solids[empty]) > 0.95 * float(solids[name].volume()):
                raise ValueError(f"{name} lies inside {empty}, which has to stay empty")

    active = solids["design"]
    for name in keep_out:
        active = active - solids[name]
    for name in (*fixed, *loads):
        active = active + solids[name]
    volume = float(active.volume())
    if voxel_mm is None:
        voxel_mm = max(0.8, math.ceil((volume / _COMFORTABLE) ** (1 / 3) * 10) / 10)
    if not 0.2 <= voxel_mm <= 20:
        raise ValueError("voxel_mm must be between 0.2 and 20")
    voxels = volume / voxel_mm**3
    if voxels > _LIMIT:
        raise ValueError(f"{voxels:,.0f} voxels are too many; use voxel_mm of at least {math.ceil((volume / _LIMIT) ** (1 / 3) * 10) / 10:g}")

    warnings = [
        f"{name} is only {min(meshes[name].extents):g} mm thick, too thin for {voxel_mm:g} mm voxels; thicken it to {_VOXELS_ACROSS * voxel_mm:.1f} mm or use smaller voxels"
        for name in (*fixed, *loads)
        if min(meshes[name].extents) < _VOXELS_ACROSS * voxel_mm
    ]

    target = Path(folder)
    target.mkdir(parents=True, exist_ok=True)
    for name, mesh in meshes.items():
        mesh.export(str(target / f"{name}.stl"))
    density = float((material_info(key) or {}).get("density_g_cm3", 1.24))
    lines = ["name: part", "", "regions:", "  design: design.stl", "  fixed:", *(f"    - {n}.stl" for n in fixed)]
    if keep_out:
        lines += ["  keep_out:", *(f"    - {n}.stl" for n in keep_out)]
    lines += ["  load:", *(f"    {n}: {n}.stl" for n in loads), "", "load_cases:"]
    for case, entries in forces.items():
        lines += [f"  - name: {case}", "    weight: 1.0", "    forces:"]
        for region, force in entries:
            lines += [f"      - region: {region}", f"        force: {json.dumps(force)}"]
    lines += [
        "",
        "material:",
        f"  E: {STIFFNESS_MPA[key]:.1f}",
        "  nu: 0.35",
        f"  density: {density}",
        "",
        "settings:",
        f"  voxel_size: {float(voxel_mm)}",
        f"  volume_fraction: {float(fraction)}",
        f"  iterations: {int(iterations)}",
        "",
    ]
    problem = target / "problem.yaml"
    problem.write_text("\n".join(lines), encoding="utf-8")
    return {
        "problem": str(problem),
        "voxel_mm": float(voxel_mm),
        "voxels": round(voxels),
        "thinnest_member_mm": round(1.5 * voxel_mm, 1),
        "warnings": warnings,
        "full_block_g": round(volume * density / 1000, 1),
        "next": [f"topopt check {problem}", f"topopt render {problem}", f"topopt run {problem} --out {target / 'run'}"],
        "result": str(target / "run" / "result" / "final.stl"),
    }


def weight_n(kilograms: float, *, safety: float = 3.0) -> list[float]:
    """Downward force of a weight, three times the real one unless told otherwise."""
    if not kilograms > 0 or not safety >= 1:
        raise ValueError("kilograms must be positive and safety at least 1")
    return [0.0, 0.0, -round(kilograms * GRAVITY * safety, 2)]
