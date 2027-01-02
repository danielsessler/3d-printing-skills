"""How hard a shape is to print on an ordinary FDM printer, beyond overhangs and wall thickness.

Thin free-standing sticks wobble under the nozzle, and many small islands per
layer mean thousands of travel moves that leave strings. Both look fine in a
picture and pass a mesh check.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

# Cross-sections below this area have little to hold on to.
SMALL_MM2 = 40.0
# Shorter ones are finished before they can wobble.
STICK_MM = 8.0
LEVELS = ("easy", "needs care", "hard")


def _solid(mesh):
    import manifold3d

    solid = manifold3d.Manifold(
        manifold3d.Mesh(np.asarray(mesh.vertices, dtype=np.float32), np.asarray(mesh.faces, dtype=np.uint32))
    )
    return solid if solid.status() == manifold3d.Error.NoError and not solid.is_empty() else None


def _width(area: float, outline: float) -> float:
    """Width of a strip, or the diameter of a round island."""
    half = outline / 2
    rest = half * half - 4 * area
    return (half - math.sqrt(rest)) / 2 if rest > 0 else 4 * area / max(outline, 1e-9)


def layer_profile(mesh) -> dict[str, float]:
    """Number of small islands per layer, and the most slender piece that stands free while printing."""
    solid = _solid(mesh)
    low, high = float(mesh.bounds[0][2]), float(mesh.bounds[1][2])
    empty = {"small_islands": 0, "mean_islands": 0.0, "slender_ratio": 0.0, "slender_height_mm": 0.0, "slender_width_mm": 0.0, "slender_count": 0}
    if solid is None or high - low < 2.0:
        return empty
    step = max((high - low) / 120, 1.0)
    counts, before = [], []
    worst = (0.0, 0.0, 0.0)
    sticks = 0
    for z in np.arange(low + step / 2, high, step):
        now = []
        for island in solid.slice(float(z)).decompose():
            area = island.area()
            if area < 0.05:
                continue
            x0, y0, x1, y1 = island.bounds()
            outline = sum(float(np.linalg.norm(np.diff(np.vstack([ring, ring[:1]]), axis=0), axis=1).sum()) for ring in map(np.asarray, island.to_polygons()))
            now.append({"area": area, "box": (x0, y0, x1, y1), "width": max(_width(area, outline), 0.1), "free": 0.0, "thin": 0.0})
        for item in now:
            if item["area"] >= SMALL_MM2:
                continue
            x0, y0, x1, y1 = item["box"]
            under = [b for b in before if b["box"][0] < x1 + step / 2 and b["box"][2] > x0 - step / 2 and b["box"][1] < y1 + step / 2 and b["box"][3] > y0 - step / 2]
            # Standing on something big, or where sticks have just been joined, it starts anew.
            if len(under) == 1 and under[0]["area"] < SMALL_MM2:
                item["free"] = under[0]["free"] + step
                item["thin"] = min(under[0]["thin"], item["width"])
            else:
                item["free"], item["thin"] = step, item["width"]
            ratio = item["free"] / item["thin"]
            if ratio > worst[0] and item["free"] >= STICK_MM:
                worst = (ratio, item["free"], item["thin"])
        sticks = max(sticks, sum(1 for i in now if i["free"] >= STICK_MM and i["free"] / i["thin"] > 8))
        counts.append(sum(1 for i in now if i["area"] < SMALL_MM2))
        before = now
    # A count that lasts for a few layers only is a detail, such as raised lines, not a habit of the part.
    lasting = sorted(counts, reverse=True)[min(math.ceil(6.0 / step), len(counts)) - 1] if counts else 0
    return {
        "small_islands": int(lasting),
        "mean_islands": round(float(np.mean(counts)), 1) if counts else 0.0,
        "slender_ratio": round(worst[0], 1),
        "slender_height_mm": round(worst[1], 1),
        "slender_width_mm": round(worst[2], 1),
        "slender_count": int(sticks),
    }


def judge_layers(profile: dict[str, float]) -> tuple[int, list[str]]:
    """Level (index into LEVELS) and reasons for what layer_profile measured."""
    level, reasons = 0, []
    ratio, count, islands = profile["slender_ratio"], profile["slender_count"], profile["small_islands"]
    if ratio > 10:
        level = 2 if ratio > 20 or count > 10 else 1
        sticks = f"{count} thin sticks" if count > 1 else "a thin stick"
        reasons.append(
            f"{sticks} standing free, up to {profile['slender_height_mm']:.0f} mm tall and only {profile['slender_width_mm']:.1f} mm thick"
        )
    if islands > 12:
        level = max(level, 2 if islands > 40 else 1)
        reasons.append(f"up to {islands} small islands per layer, which leave strings")
    return level, reasons


def _turns() -> list[np.ndarray]:
    """As drawn, and with each of the other five sides on the bed."""
    from trimesh.transformations import rotation_matrix as turn

    half = math.pi / 2
    x, y = (1, 0, 0), (0, 1, 0)
    return [np.eye(4), turn(2 * half, x), turn(half, x), turn(-half, x), turn(half, y), turn(-half, y)]


def _bodies(mesh) -> list[Any]:
    """Separate solids, after joining the ones that overlap. Sealed hollows stay hollow."""
    import manifold3d
    import trimesh

    shells = mesh.split(only_watertight=True)
    outer = sorted((s for s in shells if s.volume > 0), key=lambda s: s.volume)
    hollows: dict[int, list] = {}
    for shell in shells:
        if shell.volume >= 0:
            continue
        # A hollow is an inside-out surface and belongs to the smallest piece around it.
        around = (i for i, o in enumerate(outer) if (o.bounds[0] <= shell.bounds[0]).all() and (o.bounds[1] >= shell.bounds[1]).all() and o.volume > -shell.volume)
        owner = next(around, None)
        if owner is not None:
            shell.invert()
            hollows.setdefault(owner, []).append(shell)
    parts = []
    for i, shell in enumerate(outer):
        solid = _solid(shell)
        if solid is None:
            continue
        for hollow in filter(None, map(_solid, hollows.get(i, []))):
            solid -= hollow
        parts.append(solid)
    if not parts:
        return [mesh]
    joined = manifold3d.Manifold.batch_boolean(parts, manifold3d.OpType.Add) if len(parts) > 1 else parts[0]
    solids = []
    for solid in joined.decompose():
        raw = solid.to_mesh()
        solids.append(trimesh.Trimesh(np.asarray(raw.vert_properties)[:, :3], np.asarray(raw.tri_verts)))
    return solids


def _rate_body(mesh, bed: list[float], nozzle_mm: float, limit_deg: float) -> dict[str, Any]:
    from .mesh import _overhang_stats, _thickness_stats, flat_area
    from .rules import estimate_material

    options = []
    for index, turn in enumerate(_turns()):
        turned = mesh.copy()
        turned.apply_transform(turn)
        turned.apply_translation(-turned.bounds[0])
        size = turned.extents
        fits = size[2] <= bed[2] and (
            (size[0] <= bed[0] and size[1] <= bed[1]) or (size[1] <= bed[0] and size[0] <= bed[1])
        )
        vertices = np.asarray(turned.vertices)
        hanging = _overhang_stats(turned, vertices, limit_deg)
        # A bridge longer than the printer can span sags and needs supports like any other ceiling.
        long = [b["area_mm2"] for b in hanging["bridges"] if b["span_mm"] > hanging["max_bridge_mm"]]
        over, places = hanging["area_mm2"] + sum(long), hanging["patches"] + len(long)
        on_bed = (vertices[turned.faces][:, :, 2].max(axis=1) < 0.05)
        contact = float(turned.area_faces[on_bed].sum())
        wobble = size[2] / max(math.sqrt(contact), 0.1)
        # Supports cost most, then a small footprint; what is drawn upright stays upright when it is as good.
        cost = (0 if fits else 1e6) + over + (200 if wobble > 8 else 0) + (0 if index == 0 else 5)
        options.append((cost, index, turned, fits, over, places, contact))
    options.sort(key=lambda o: o[:2])
    best = None
    for cost, _, turned, fits, over, places, contact in options[:3]:
        profile = layer_profile(turned)
        level, reasons = judge_layers(profile)
        if not fits:
            level, reasons = 2, ["does not fit the bed in one piece", *reasons]
        share = over / max(float(turned.area), 1e-6)
        if over > 100 and share > 0.01:
            # Supports in many places are as much trouble as large ones: they scar and break thin parts.
            much = share > 0.12 or places > 8
            level = max(level, 2 if much else 1)
            reasons.append(f"hangs in the air in {places} places" if places > 8 else "needs a lot of supports" if much else "needs some supports")
        if contact < 30 or turned.extents[2] / math.sqrt(contact) > 8:
            level = max(level, 1)
            reasons.append("stands on a very small foot")
        if best is None or (level, cost) < best[:2]:
            best = (level, cost, reasons, turned, profile["mean_islands"])
        if level == 0:
            break
    level, _, reasons, turned, islands = best
    thin = _thickness_stats(turned, np.asarray(turned.vertices), 2 * nozzle_mm - 0.05)
    if thin.get("thin_area_fraction", 0.0) > 0.05:
        level = max(level, 1)
        reasons.append("walls thinner than two lines")
    facts = {
        "volume_mm3": float(turned.volume),
        "surface_area_mm2": float(turned.area),
        "flat_area_mm2": flat_area(turned),
        "extents_mm": [float(v) for v in turned.extents],
    }
    estimate = estimate_material(facts, "pla", nozzle_mm=nozzle_mm, perimeters=3, infill_pct=15)
    # Every small island costs a travel move with a retraction on each 0.2 mm layer.
    travel = islands * float(turned.extents[2]) / 0.2 * 0.3 / 60
    return {"level": level, "reasons": reasons, "grams": estimate["part_g"], "minutes": estimate["per_unit_time_min"] + travel}


def rate(part: Any, *, bed_mm: list[float] | None = None, nozzle_mm: float | None = None, limit_deg: float = 50.0) -> dict[str, Any]:
    """Rough rating of a part or of a mapping of pieces, each body in its best position.

    Returns the level, the reasons, and pieces, grams and hours for everything
    together at normal strength. It is meant for rough shapes; verify checks the
    final ones.
    """
    from collections.abc import Mapping

    from . import paths as pths
    from .helpers import as_mesh
    from .timeline import _lighter

    printer = pths.load_config()["printer"]
    bed = list(bed_mm or printer["bed_mm"])
    nozzle = float(nozzle_mm or printer["nozzle_mm"] or 0.4)
    bodies: dict[tuple, list] = {}
    for shape in part.values() if isinstance(part, Mapping) else [part]:
        for body in _bodies(_lighter(as_mesh(shape), 60_000)):
            if abs(float(body.volume)) < 5.0:
                continue
            # The same size and surface means the same piece printed again.
            key = (round(float(body.volume), -1), round(float(body.area), -1))
            bodies.setdefault(key, [body, 0])[1] += 1
    rated = [(_rate_body(body, bed, nozzle, limit_deg), count) for body, count in sorted(bodies.values(), key=lambda b: -b[0].volume)[:12]]
    pieces = sum(count for _, count in bodies.values())
    if not rated:
        return {"level": LEVELS[0], "reasons": [], "pieces": 0, "grams": 0.0, "hours": 0.0}
    known = sum(count for _, count in rated)
    factor = pieces / known  # small left-over pieces count like the average
    level = max(r["level"] for r, _ in rated)
    reasons = list(dict.fromkeys(text for r, _ in sorted(rated, key=lambda x: -x[0]["level"]) for text in r["reasons"]))
    hours = sum(r["minutes"] * n for r, n in rated) * factor / 60
    if pieces > 12:
        level = max(level, 2 if pieces > 40 else 1)
        reasons.append(f"{pieces} pieces to print and put together")
    if hours > 24:
        level = max(level, 1)
        reasons.append("very long to print")
    return {
        "level": LEVELS[level],
        "reasons": reasons,
        "pieces": pieces,
        "grams": round(sum(r["grams"] * n for r, n in rated) * factor, 1),
        "hours": round(hours, 1),
    }


def describe(rating: dict[str, Any]) -> str:
    """One line for a picture, such as 'easy to print · about 45 g, 1.5 h'."""
    grams, hours = rating["grams"], rating["hours"]
    weight = f"{grams / 1000:.1f} kg" if grams >= 950 else f"{max(round(grams, -1 if grams >= 100 else 0), 1):.0f} g"
    time = f"{max(hours * 60, 5):.0f} min" if hours < 1 else f"{hours:.0f} h" if hours >= 10 else f"{hours:.1f} h"
    pieces = f"{rating['pieces']} pieces, " if rating["pieces"] > 1 else ""
    level = {"easy": "easy to print", "needs care": "needs care", "hard": "HARD to print"}[rating["level"]]
    return f"{level} · {pieces}about {weight}, {time}"
