"""Light mesh operations for existing STL files (fast path with manifold3d)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np

from .mesh import analyze_mesh, load_mesh

_ALLOWED_OUTPUT_SUFFIXES = {".stl", ".obj", ".ply", ".3mf"}


def _finite_vec3(values: tuple[float, float, float] | list[float] | None, name: str) -> tuple[float, float, float] | None:
    if values is None:
        return None
    if not isinstance(values, (list, tuple)) or len(values) != 3:
        raise ValueError(f"{name} must be three comma-separated numbers")
    out = []
    for value in values:
        if isinstance(value, bool):
            raise ValueError(f"{name} values must be numbers")
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name} values must be numbers") from exc
        if not math.isfinite(number):
            raise ValueError(f"{name} values must be finite")
        out.append(number)
    return (out[0], out[1], out[2])


def _check_output_path(out: str | Path, inputs: list[str | Path]) -> Path:
    out_path = Path(out)
    if out_path.exists() and out_path.is_dir():
        raise ValueError(f"Output path is a directory: {out_path}")
    if out_path.suffix.lower() not in _ALLOWED_OUTPUT_SUFFIXES:
        raise ValueError(f"Unsupported output format {out_path.suffix!r}; use .stl, .obj, .ply or .3mf")
    resolved_out = out_path.resolve()
    for item in inputs:
        if resolved_out == Path(item).resolve():
            raise ValueError(f"Output path must differ from input file: {out_path}")
    return out_path


def transform_mesh(
    path: str | Path,
    out: str | Path,
    *,
    scale: float | None = None,
    rotate_xyz_deg: tuple[float, float, float] | None = None,
    translate_xyz: tuple[float, float, float] | None = None,
    seat: bool = True,
    orient: int | None = None,
    overhang_limit_deg: float = 45.0,
    bed_mm: list[float] | None = None,
) -> dict[str, Any]:
    """Apply scale/rotation/translation/orientation and write a new STL. Input untouched."""
    out_path = _check_output_path(out, [path])
    if scale is not None:
        if isinstance(scale, bool):
            raise ValueError("scale must be a positive number")
        try:
            scale_f = float(scale)
        except (TypeError, ValueError) as exc:
            raise ValueError("scale must be a positive number") from exc
        if not math.isfinite(scale_f) or scale_f <= 0:
            raise ValueError("scale must be a positive finite number")
    else:
        scale_f = None
    rot = _finite_vec3(rotate_xyz_deg, "rotate_xyz_deg") if rotate_xyz_deg is not None else None
    trans = _finite_vec3(translate_xyz, "translate_xyz") if translate_xyz is not None else None
    mesh = load_mesh(path)
    if scale_f is not None and scale_f != 1.0:
        mesh.apply_scale(scale_f)
    if rot is not None:
        from scipy.spatial.transform import Rotation

        mat = Rotation.from_euler("xyz", rot, degrees=True).as_matrix()
        mesh.apply_transform(np.block([[mat, np.zeros((3, 1))], [np.zeros((1, 3)), 1.0]]))
    if orient is not None:
        if isinstance(orient, bool) or not isinstance(orient, int):
            raise ValueError("orient must be an integer candidate index")
        analysis = analyze_mesh(mesh, overhang_limit_deg=overhang_limit_deg, bed_mm=bed_mm)
        cands = analysis["orientation_candidates"]
        if not cands:
            raise ValueError("No orientation candidates available")
        if not (0 <= orient < len(cands)):
            raise ValueError(f"orient index {orient} out of range (0..{len(cands) - 1})")
        from scipy.spatial.transform import Rotation

        mat = Rotation.from_euler("xyz", cands[orient]["euler_xyz_deg"], degrees=True).as_matrix()
        mesh.apply_transform(np.block([[mat, np.zeros((3, 1))], [np.zeros((1, 3)), 1.0]]))
    if trans is not None:
        mesh.apply_translation(np.asarray(trans, dtype=float))
    if seat:
        mesh.apply_translation([0.0, 0.0, -float(mesh.vertices[:, 2].min())])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    mesh.export(str(out_path))
    return {
        "input": str(Path(path).resolve()),
        "output": str(out_path.resolve()),
        "extents_mm": [round(float(x), 3) for x in mesh.extents],
        "triangles": int(len(mesh.faces)),
    }


def boolean_mesh(
    base: str | Path,
    other: str | Path,
    out: str | Path,
    *,
    op: str = "union",
    seat: bool = True,
) -> dict[str, Any]:
    """Union/difference/intersect two meshes using manifold3d (fast, guaranteed manifold)."""
    import trimesh

    out_path = _check_output_path(out, [base, other])
    a = load_mesh(base)
    b = load_mesh(other)
    op_low = str(op).lower()
    if op_low == "union":
        result = trimesh.boolean.union([a, b], engine="manifold")
    elif op_low in {"difference", "subtract"}:
        result = trimesh.boolean.difference([a, b], engine="manifold")
    elif op_low in {"intersect", "intersection"}:
        result = trimesh.boolean.intersection([a, b], engine="manifold")
    else:
        raise ValueError("op must be union, difference, or intersection")
    if result is None or len(getattr(result, "faces", [])) == 0 or float(result.area) <= 0:
        raise ValueError(f"Boolean {op_low} produced an empty mesh (inputs may not overlap or cancel out)")
    if seat:
        result.apply_translation([0.0, 0.0, -float(result.vertices[:, 2].min())])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    result.export(str(out_path))
    return {
        "input": [str(Path(base).resolve()), str(Path(other).resolve())],
        "output": str(out_path.resolve()),
        "operation": op_low,
        "extents_mm": [round(float(x), 3) for x in result.extents],
        "volume_mm3": round(float(abs(result.volume)), 2),
        "watertight": bool(result.is_watertight),
        "triangles": int(len(result.faces)),
    }
