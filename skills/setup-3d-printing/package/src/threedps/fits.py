"""Measure the gaps between separate parts that are placed as they will be assembled.

The gap is taken along the surface normal, from both parts, so that it is the gap a
caliper would find and not the distance to the nearest edge. Surfaces that only rest on
each other in the direction of assembly (a lid on its rim) do not count as the fit.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np

AXES = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}
# A model gap may differ this much from the declared one: rounding and the facets of round parts.
TOLERANCE_MM = 0.05
# Smaller overlaps come from the facets of curved surfaces that touch.
OVERLAP_MM3 = 0.5
_REACH_MM = 1.0
_BINS = 12
_MIN_SAMPLES = 8


def _solid(mesh, name: str):
    import manifold3d

    if mesh.is_volume:
        solid = manifold3d.Manifold(
            manifold3d.Mesh64(np.asarray(mesh.vertices, dtype=np.float64), np.asarray(mesh.faces, dtype=np.uint64))
        )
        if solid.status() == manifold3d.Error.NoError and not solid.is_empty():
            return solid
    raise ValueError(f"{name} is not a closed solid; check it with `3dps verify` and repair its source first")


def parse_axis(value: Any) -> np.ndarray:
    """'x', 'y', 'z' or [dx, dy, dz] as a unit vector."""
    if isinstance(value, str) and value.strip().lower() in AXES:
        return np.array(AXES[value.strip().lower()])
    if isinstance(value, (list, tuple)) and len(value) == 3 and not any(isinstance(v, (bool, str)) for v in value):
        vector = np.array([float(v) for v in value])
        length = float(np.linalg.norm(vector))
        if math.isfinite(length) and length > 1e-9:
            return vector / length
    raise ValueError(f"axis must be x, y, z or [dx, dy, dz], got {value!r}")


def _first_hit(solid, start: np.ndarray, direction: np.ndarray, reach: float):
    hits = solid.ray_cast(tuple(start), tuple(start + direction * reach))
    if not hits:
        return None
    hit = min(hits, key=lambda h: h.distance)
    return float(np.linalg.norm(np.asarray(hit.position) - start)), float(np.dot(hit.normal, direction))


def _side_gaps(mesh, other, axis: np.ndarray, reach: float) -> tuple[np.ndarray, np.ndarray]:
    """Gaps from one part's side faces to the other part, and the outward normal at each place."""
    import trimesh

    normals = mesh.face_normals
    low, high = other.bounds[0] - reach, other.bounds[1] + reach
    near = np.all((mesh.triangles.max(axis=1) >= low) & (mesh.triangles.min(axis=1) <= high), axis=1)
    # Cones (45° hinges) still count as side faces, a seat or a stop does not.
    faces = np.flatnonzero(near & (np.abs(normals @ axis) < 0.8))
    if not len(faces):
        return np.empty(0), np.empty((0, 3))
    weight = mesh.area_faces[faces]
    count = int(np.clip(weight.sum() / 0.3, 1500, 8000))
    points, picked = trimesh.sample.sample_surface(mesh, count, face_weight=np.where(np.isin(np.arange(len(normals)), faces), mesh.area_faces, 0.0), seed=0)
    inside_box = np.all((points >= low) & (points <= high), axis=1)
    points, directions = points[inside_box], normals[picked[inside_box]]

    solid = _solid(other, "part")
    eps = 0.005
    gaps, kept = [], []
    for point, normal in zip(points, directions):
        # Inside the other part, the first surface met on the way back is one that is left: an overlap.
        back = _first_hit(solid, point + normal * eps, -normal, reach + eps)
        if back and back[1] > 0.85:
            gaps.append(-max(back[0] - eps, 0.0))
            kept.append(normal)
            continue
        ahead = _first_hit(solid, point - normal * eps, normal, reach + eps)
        if ahead and ahead[1] < -0.85:
            gaps.append(max(ahead[0] - eps, 0.0))
            kept.append(normal)
    return np.array(gaps), np.array(kept).reshape(-1, 3)


def measure_gap(a, b, axis: Any, *, reach: float = _REACH_MM) -> dict[str, Any] | None:
    """Gap per side between two parts, looking across the axis along which they go together.

    gap_mm is the mean of two opposite sides, so a part that is drawn off-centre still gives
    its real clearance; with several pairs of sides the tightest one counts. None means the
    parts have no facing sides within reach.
    """
    direction = parse_axis(axis)
    gaps_a, normals_a = _side_gaps(a, b, direction, reach)
    gaps_b, normals_b = _side_gaps(b, a, direction, reach)
    gaps = np.concatenate([gaps_a, gaps_b])
    normals = np.concatenate([normals_a, -normals_b])
    if len(gaps) < _MIN_SAMPLES:
        return None
    helper = np.array(AXES["x"]) if abs(direction[0]) < 0.9 else np.array(AXES["y"])
    u = np.cross(direction, helper)
    u /= np.linalg.norm(u)
    v = np.cross(direction, u)
    bins = np.round(np.arctan2(normals @ v, normals @ u) / (2 * np.pi / _BINS)).astype(int) % _BINS
    # The tight places decide, but a few stray samples at an edge must not.
    sides = {int(k): float(np.percentile(gaps[bins == k], 5)) for k in np.unique(bins) if (bins == k).sum() >= _MIN_SAMPLES}
    if not sides:
        return None
    half = _BINS // 2
    pairs = [(sides[k], sides[k + half]) for k in range(half) if k in sides and k + half in sides]
    means = [(p + q) / 2 for p, q in pairs]
    gap = min(means) if means else min(sides.values())
    return {
        "gap_mm": round(gap, 3),
        "smallest_mm": round(min(sides.values()), 3),
        "largest_mm": round(max(sides.values()), 3),
        "one_sided": not pairs,
        "off_center": any(abs(p - q) > 2 * TOLERANCE_MM for p, q in pairs),
    }


def _overlap_mm3(a, b) -> float:
    return float((a ^ b).volume())


def check_motion(parts: dict[str, Any], motion: dict[str, Any], allowed: dict[frozenset, float] | None = None) -> dict[str, Any]:
    """Move one part step by step and report the first collision with any other part."""
    name = motion["part"]
    if name not in parts:
        raise ValueError(f"Unknown part {name!r} in a movement. Parts: {', '.join(parts)}")
    axis = parse_axis(motion["axis"])
    turning = motion["kind"] == "turn"
    amount = float(motion["amount"])
    if not math.isfinite(amount) or amount == 0:
        raise ValueError("A movement needs a distance or an angle other than 0")
    solids = {key: _solid(mesh, key) for key, mesh in parts.items()}
    allowed = allowed or {}
    steps = int(np.clip(math.ceil(abs(amount) / (3.0 if turning else 0.5)), 12, 180))
    unit = "°" if turning else "mm"
    result = {"part": name, "kind": motion["kind"], "axis": motion["axis"], "amount": amount, "unit": unit, "blocked": None}
    import trimesh

    for step in range(1, steps + 1):
        value = amount * step / steps
        if turning:
            matrix = trimesh.transformations.rotation_matrix(math.radians(value), axis, motion.get("point") or (0, 0, 0))
        else:
            matrix = trimesh.transformations.translation_matrix(axis * value)
        moved = solids[name].transform(matrix[:3, :4])
        for other, solid in solids.items():
            if other == name:
                continue
            volume = _overlap_mm3(moved, solid)
            if volume > allowed.get(frozenset((name, other)), 0.0) + OVERLAP_MM3:
                result["blocked"] = {"at": round(value, 1), "by": other, "overlap_mm3": round(volume, 1)}
                return result
    return result


def _finding(fid: str, severity: str, message: str, fix: str | None) -> dict[str, Any]:
    return {"id": fid, "severity": severity, "category": "fits", "message": message, "fix": fix, "location": None, "source": "3dps"}


def check_assembly(parts: dict[str, Any], clearances: list[dict[str, Any]], motions: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Compare declared fits with the modelled ones, and look for parts that are in each other's way."""
    if len(parts) < 2:
        raise ValueError("A fit needs at least two parts, all placed as they will be assembled")
    names = list(parts)
    solids = {name: _solid(mesh, name) for name, mesh in parts.items()}
    findings: list[dict[str, Any]] = []
    joints: list[dict[str, Any]] = []
    press_pairs: set[frozenset] = set()
    declared: set[frozenset] = set()

    for index, entry in enumerate(clearances):
        between = entry.get("between")
        if not between:
            continue
        label = entry.get("name") or " / ".join(between)
        unknown = [n for n in between if n not in parts]
        if unknown:
            findings.append(_finding(f"ASM-{index}-PART", "warning", f"{label}: not measured, no part is called {', '.join(unknown)}. Parts: {', '.join(names)}.", "Name the files like the parts in clearances[].between."))
            continue
        pair = frozenset(between)
        declared.add(pair)
        kind = str(entry.get("kind") or "").lower()
        if kind == "press":
            press_pairs.add(pair)
        designed = entry.get("designed_mm")
        reach = max(_REACH_MM, 2.0 * float(designed or 0.0))
        measured = measure_gap(parts[between[0]], parts[between[1]], entry["axis"], reach=reach)
        joints.append({"index": index, "name": label, "between": list(between), "kind": kind or None, "designed_mm": designed, "measured": measured})
        if measured is None:
            findings.append(_finding(f"ASM-{index}-FAR", "warning", f"{label}: {between[0]} and {between[1]} have no facing sides within {reach:g} mm.", "Export both parts in their assembled position, and check that axis is the direction in which they go together."))
        elif designed is not None and abs(measured["gap_mm"] - float(designed)) > TOLERANCE_MM + 1e-9:
            tighter = measured["gap_mm"] < float(designed)
            findings.append(
                _finding(
                    f"ASM-{index}-GAP",
                    "error" if tighter else "warning",
                    f"{label}: {designed:g} mm per side is declared, but the model has {measured['gap_mm']:.2f} mm ({'too tight' if tighter else 'looser than planned'}).",
                    "Correct the part in its source, or the declared gap if the model is right.",
                )
            )

    overlaps: list[dict[str, Any]] = []
    allowed: dict[frozenset, float] = {}
    undeclared: list[dict[str, Any]] = []
    for i, first in enumerate(names):
        for second in names[i + 1 :]:
            pair = frozenset((first, second))
            volume = _overlap_mm3(solids[first], solids[second])
            allowed[pair] = volume
            if volume > OVERLAP_MM3:
                overlaps.append({"between": [first, second], "overlap_mm3": round(volume, 1), "intended": pair in press_pairs})
                if pair not in press_pairs:
                    findings.append(_finding("ASM-HIT", "error", f"{first} and {second} are in the same place: they overlap by {volume:.1f} mm³.", "Move or cut one of them, or declare the joint as press if the squeeze is intended."))
            elif pair not in declared:
                gap = float(solids[first].min_gap(solids[second], _REACH_MM))
                if gap < _REACH_MM:
                    undeclared.append({"between": [first, second], "closest_mm": round(gap, 2)})

    moves = []
    for motion in motions or []:
        result = check_motion(parts, motion, allowed)
        moves.append(result)
        if result["blocked"]:
            hit = result["blocked"]
            findings.append(
                _finding(
                    "ASM-MOVE",
                    "error",
                    f"{result['part']} cannot {'turn' if result['kind'] == 'turn' else 'slide'} {result['amount']:g} {result['unit']} along {result['axis']}: at {hit['at']:g} {result['unit']} it hits {hit['by']}.",
                    "Make room on the way, or shorten the movement. A snap hook that bends out of the way is expected to hit here; then check its bending instead.",
                )
            )
    return {"parts": names, "joints": joints, "overlaps": overlaps, "undeclared": undeclared, "motions": moves, "findings": findings}


def check_files(files: list[str | Path], clearances: list[dict[str, Any]], motions: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    from .mesh import load_mesh

    parts: dict[str, Any] = {}
    for file in map(Path, files):
        if not file.is_file():
            raise ValueError(f"model file not found: {file}")
        if file.stem in parts:
            raise ValueError(f"two parts are called {file.stem}; rename one")
        parts[file.stem] = load_mesh(file)
    return check_assembly(parts, clearances, motions)


def render_assembly(result: dict[str, Any], *, with_findings: bool = True) -> str:
    lines = []
    for joint in result["joints"]:
        measured = joint["measured"]
        if measured is None:
            continue
        plan = "" if joint["designed_mm"] is None else f", declared {joint['designed_mm']:g} mm"
        text = f"Fit {joint['name']} ({joint['kind'] or 'no kind'}): {measured['gap_mm']:.2f} mm per side in the model{plan}"
        if measured["off_center"]:
            text += f"; drawn off-centre ({measured['smallest_mm']:.2f} to {measured['largest_mm']:.2f} mm)"
        if measured["one_sided"]:
            text += "; only one side faces the other part"
        lines.append(text)
    for motion in result["motions"]:
        if not motion["blocked"]:
            lines.append(f"{motion['part']} can {'turn' if motion['kind'] == 'turn' else 'slide'} {motion['amount']:g} {motion['unit']} along {motion['axis']} without hitting anything")
    for pair in result["undeclared"]:
        lines.append(f"Not declared as a fit: {' and '.join(pair['between'])}, {pair['closest_mm']:.2f} mm apart at the closest place")
    if with_findings:
        for finding in result["findings"]:
            lines.append(f"[{finding['severity']}] {finding['id']}: {finding['message']}")
            if finding["fix"]:
                lines.append(f"   → {finding['fix']}")
        if not result["findings"]:
            lines.append("No collision, and every declared fit matches the model.")
    return "\n".join(lines)
