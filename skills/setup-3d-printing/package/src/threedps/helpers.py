"""Small build123d helper library for parametric, printable parts.

Import from a generated part script:

    from threedps.helpers import *

All dimensions are millimetres. Parts are solid B-rep shapes; export_part()
writes STL/STEP and checks watertightness via threedps.mesh.

build123d is imported lazily so commands that do not author CAD stay fast.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any


def _b123d():
    import build123d as b

    return b


def _number(value: Any, name: str, *, positive: bool = True, allow_zero: bool = False) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number, got {value!r}")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number, got {value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite, got {value!r}")
    if positive and (number < 0 or (number == 0 and not allow_zero)):
        raise ValueError(f"{name} must be {'non-negative' if allow_zero else 'positive'}, got {value!r}")
    return number


def box(length: float, width: float, height: float, *, centered_xy: bool = False):
    """Rectangular solid with its bottom on Z=0 (or centered XY)."""
    length = _number(length, "length")
    width = _number(width, "width")
    height = _number(height, "height")
    b = _b123d()
    align = (b.Align.CENTER, b.Align.CENTER, b.Align.MIN) if centered_xy else (b.Align.MIN, b.Align.MIN, b.Align.MIN)
    return b.Box(length, width, height, align=align)


def cylinder(diameter: float, height: float, *, centered_xy: bool = True):
    """Vertical cylinder (axis Z) with its bottom on Z=0."""
    diameter = _number(diameter, "diameter")
    height = _number(height, "height")
    b = _b123d()
    align = (b.Align.CENTER, b.Align.CENTER, b.Align.MIN) if centered_xy else (b.Align.MIN, b.Align.MIN, b.Align.MIN)
    return b.Cylinder(diameter / 2.0, height, align=align)


def tube(outer_diameter: float, inner_diameter: float, height: float):
    """Hollow vertical tube with bottom on Z=0."""
    outer_diameter = _number(outer_diameter, "outer_diameter")
    inner_diameter = _number(inner_diameter, "inner_diameter")
    height = _number(height, "height")
    if inner_diameter >= outer_diameter:
        raise ValueError("inner_diameter must be smaller than outer_diameter")
    outer = cylinder(outer_diameter, height)
    inner = cylinder(inner_diameter, height + 2.0)
    return outer - _translate(inner, 0, 0, -1.0)


def _translate(shape, x: float = 0.0, y: float = 0.0, z: float = 0.0):
    b = _b123d()
    return b.Pos(x, y, z) * shape


def _is_mesh(shape: Any) -> bool:
    import trimesh

    return isinstance(shape, trimesh.Trimesh)


def as_mesh(shape: Any):
    """Any shape (build123d, trimesh, model file or a list of them) as a trimesh mesh in mm."""
    import trimesh

    from .mesh import load_mesh

    if isinstance(shape, (str, Path)):
        return load_mesh(shape)
    if _is_mesh(shape):
        return shape.copy()
    if isinstance(shape, (list, tuple)):
        return trimesh.util.concatenate([as_mesh(s) for s in shape])
    if hasattr(shape, "tessellate"):
        points, triangles = shape.tessellate(0.1, 0.3)
        mesh = trimesh.Trimesh([(p.X, p.Y, p.Z) for p in points], triangles)
        if len(mesh.faces):
            return mesh
    raise ValueError(f"Cannot use {type(shape).__name__}: pass a build123d solid, a trimesh mesh or a model file")


def vase(radius, height: float, *, wall: float = 2.0, floor: float = 2.0, inside: float | None = None, steps: int = 240, layer: float = 1.0):
    """Free-form pot, shade or cup as a trimesh mesh: pleats, twists, waves, facets, bulges.

    radius(angle_deg, z) returns the outer radius in mm. The inside follows the
    outside at wall distance, or is a plain round bore of diameter inside.
    """
    import numpy as np
    import trimesh

    height, wall, floor = _number(height, "height"), _number(wall, "wall"), _number(floor, "floor")
    if floor >= height:
        raise ValueError("floor must be lower than height")
    if steps < 8:
        raise ValueError("steps must be at least 8")
    angles = np.arange(steps) * 360.0 / steps

    def rings(low: float, shrink: float, bore: float | None):
        levels = np.linspace(low, height, max(int(np.ceil((height - low) / _number(layer, "layer"))), 1) + 1)
        outer = np.array([[float(radius(float(a), float(z))) for a in angles] for z in levels])
        sizes = outer - shrink if bore is None else np.full_like(outer, bore / 2)
        if not np.isfinite(outer).all() or sizes.min() <= 0 or (outer - sizes).min() < shrink - 1e-9:
            raise ValueError("radius is too small for this wall or inside diameter somewhere")
        x, y = sizes * np.cos(np.radians(angles)), sizes * np.sin(np.radians(angles))
        return np.stack([x, y, np.repeat(levels[:, None], steps, axis=1)], axis=2).reshape(-1, 3), len(levels)

    outside, outer_rows = rings(0.0, 0.0, None)
    hollow, inner_rows = rings(floor, wall, inside)
    vertices = np.vstack([outside, hollow, [[0, 0, 0], [0, 0, floor]]])
    here = np.arange(steps)
    after = (here + 1) % steps
    faces = []

    def band(low, high, flip: bool = False) -> None:
        for quad in (np.stack([low + here, low + after, high + after], 1), np.stack([low + here, high + after, high + here], 1)):
            faces.append(quad[:, ::-1] if flip else quad)

    start = len(outside)
    for row in range(outer_rows - 1):
        band(row * steps, (row + 1) * steps)
    for row in range(inner_rows - 1):
        band(start + row * steps, start + (row + 1) * steps, flip=True)
    band((outer_rows - 1) * steps, start + (inner_rows - 1) * steps)
    bottom, top = len(vertices) - 2, len(vertices) - 1
    faces.append(np.stack([np.full(steps, bottom), after, here], 1))
    faces.append(np.stack([np.full(steps, top), start + here, start + after], 1))
    return trimesh.Trimesh(vertices, np.vstack(faces))


def flat(shape, height: float):
    """Flat artwork with holes as a solid: cutters, stamps, stencils, signs, logos.

    shape is a shapely polygon or several of them, which can be made with
    shapely's buffer (outlines), difference and union, and mirrored with
    shapely.affinity.scale(shape, -1, 1).
    """
    b = _b123d()
    height = _number(height, "height")
    solid = b.Part()
    polygons = [p for p in getattr(shape, "geoms", [shape]) if getattr(p, "area", 0) > 1e-6]
    if not polygons:
        raise ValueError("flat needs a shapely polygon with an area")
    for polygon in polygons:
        if not polygon.is_valid:
            raise ValueError("The outline crosses itself; repair it with shape.buffer(0)")
        wires = [
            b.Wire.make_polygon([(x, y, 0) for x, y, *_ in list(ring.coords)[:-1]], close=True)
            for ring in (polygon.exterior, *polygon.interiors)
        ]
        solid += b.extrude(b.Face(wires[0], wires[1:]), amount=height, dir=(0, 0, 1))
    return solid


def turned(outline: list[tuple[float, float]]):
    """Shape turned around the Z axis, as on a lathe: wheels, knobs, cones, bowls, axles.

    The outline is (radius, height) from bottom to top; it is closed along the axis.
    """
    b = _b123d()
    if len(outline) < 2:
        raise ValueError("turned needs an outline of at least 2 points")
    points = [(_number(r, "radius", positive=False, allow_zero=True), _number(h, "height", positive=False)) for r, h in outline]
    if min(r for r, _ in points) < 0:
        raise ValueError("radius cannot be negative")
    if points[0][0] > 0:
        points.insert(0, (0.0, points[0][1]))
    if points[-1][0] > 0:
        points.append((0.0, points[-1][1]))
    face = b.Face(b.Wire.make_polygon([(r, 0, h) for r, h in points], close=True))
    return b.Part() + b.revolve(face, axis=b.Axis.Z)


def cable(points: list[tuple[float, float, float]], diameter: float, *, bend: float | None = None):
    """Round cable, hose or wire along points with rounded corners, mostly as a stand-in.

    bend is the radius of the corners; the default is twice the diameter, or less
    where the points are close together.
    """
    b = _b123d()
    diameter = _number(diameter, "diameter")
    if len(points) < 2:
        raise ValueError("cable needs at least 2 points")
    spots = [b.Vector(*(_number(v, "point", positive=False) for v in p)) for p in points]
    shortest = min((q - p).length for p, q in zip(spots, spots[1:]))
    if shortest < 1e-6:
        raise ValueError("cable points must differ")
    if len(spots) == 2:
        path = b.Line(*spots)
    else:
        path = b.FilletPolyline(*spots, radius=min(_number(bend, "bend") if bend else 2 * diameter, 0.45 * shortest))
    start = b.Plane(origin=path @ 0, z_dir=path % 0)
    return b.Part() + b.sweep(start * b.Circle(diameter / 2), path=path)


def fit_gauge(cutters: list, *, height: float = 8.0, wall: float = 4.0):
    """Row of test rings, one per cutter, to find the hole size that fits before printing the part.

    Each cutter is the shape of one hole, centred on the Z axis and at least as
    tall as height, such as [cylinder(d, 20) for d in (5.8, 5.9, 6.0)]. Ring n has
    n notches in its edge. A thin strip joins the rings; cut them apart if they
    are in the way.
    """
    height, wall = _number(height, "height"), _number(wall, "wall")
    if not 1 <= len(cutters) <= 9:
        raise ValueError("fit_gauge takes 1 to 9 cutters")
    sizes = [bounding_box_mm(c)["size"] for c in cutters]
    outer = max(max(s[0], s[1]) for s in sizes) + 2 * wall
    step = outer + 3.0
    rings = []
    for n, cutter in enumerate(cutters, 1):
        ring = cylinder(outer, height) - at(cutter, 0, 0, -0.5)
        for k in range(n):
            angle = math.radians(90 + (k - (n - 1) / 2) * 28)
            ring -= at(cylinder(2.4, height + 1), outer / 2 * math.cos(angle), outer / 2 * math.sin(angle), -0.5)
        rings.append(at(ring, (n - 1) * step, 0, 0))
    gauge = rings[0]
    for n, ring in enumerate(rings[1:], 1):
        gauge = gauge + ring + at(box(5.0, 4.0, 1.0), (n - 1) * step + outer / 2 - 1.0, -2.0, 0)
    return gauge


def at(shape, x: float = 0.0, y: float = 0.0, z: float = 0.0):
    """Translate a shape (wrapper around build123d.Pos)."""
    x = _number(x, "x", positive=False)
    y = _number(y, "y", positive=False)
    z = _number(z, "z", positive=False)
    if _is_mesh(shape):
        moved = shape.copy()
        moved.apply_translation((x, y, z))
        return moved
    return _translate(shape, x, y, z)


def prism(outline: list[tuple[float, float]], length: float, *, axis: str = "x"):
    """Side profile pulled out along an axis: ramps, hooks, brackets, clips.

    The outline is (y, z) for axis x, (x, z) for axis y and (x, y) for axis z.
    It keeps its coordinates and runs from 0 to length along the axis.
    """
    b = _b123d()
    length = _number(length, "length")
    if len(outline) < 3:
        raise ValueError("prism needs an outline of at least 3 points")
    if axis not in ("x", "y", "z"):
        raise ValueError(f"axis must be x, y or z, got {axis!r}")
    place = {"x": lambda u, v: (0, u, v), "y": lambda u, v: (u, 0, v), "z": lambda u, v: (u, v, 0)}[axis]
    points = [place(_number(u, "outline", positive=False), _number(v, "outline", positive=False)) for u, v in outline]
    face = b.Face(b.Wire.make_polygon(points, close=True))
    direction = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}[axis]
    return b.Part() + b.extrude(face, amount=length, dir=direction)


def hole(part, diameter: float, x: float, y: float, *, depth: float | None = None, z: float | None = None):
    """Subtract a vertical (Z-axis) hole centred at x,y.

    - `z=None, depth=None`: through-hole across the whole part.
    - `z=None, depth=D`: blind hole starting at the part's bottom (extends down past it).
    - `z=Z, depth=None`: through-hole from height Z upward (open at the top).
    - `z=Z, depth=D`: blind hole from height Z upward.
    """
    diameter = _number(diameter, "diameter")
    bbox = part.bounding_box()
    zmin, zmax = float(bbox.min.Z), float(bbox.max.Z)
    x = _number(x, "x", positive=False)
    y = _number(y, "y", positive=False)
    if z is not None:
        z = _number(z, "z", positive=False)
    if depth is not None:
        depth = _number(depth, "depth")
    if z is None and depth is None:
        bottom = zmin - 1.0
        height = (zmax - zmin) + 2.0
    elif z is None:
        bottom = zmin - 1.0
        height = float(depth) + 1.0
    elif depth is None:
        bottom = z
        height = max((zmax - bottom) + 1.0, 0.1)
    else:
        bottom = z
        height = depth
    cutter = _translate(cylinder(diameter, height), x, y, bottom)
    return part - cutter


def clearance_hole(part, nominal_mm: float, x: float, y: float, clearance_mm: float = 0.2, **kwargs):
    """Through-hole sized nominal + 2*clearance (per-side clearance)."""
    nominal_mm = _number(nominal_mm, "nominal_mm")
    clearance_mm = _number(clearance_mm, "clearance_mm", allow_zero=True)
    return hole(part, nominal_mm + 2.0 * clearance_mm, x, y, **kwargs)


def screw_hole(
    part,
    size: str,
    x: float,
    y: float,
    *,
    use: str = "clear",
    depth: float | None = None,
    z: float | None = None,
    head: str | None = None,
):
    """Vertical hole for a metric screw such as "M3".

    use: "clear" lets the screw pass, "pilot" lets it cut into the plastic, "insert" takes a
    heat-set insert. depth and z work as in hole(). head="top" or "bottom" sinks a socket
    head there; a head at the bottom leaves a small bridge, which prints without supports.
    """
    from .hardware import screw, screw_hole_diameter

    entry = screw(size)
    bbox = part.bounding_box()
    out = hole(part, screw_hole_diameter(size, use), x, y, depth=depth, z=z)
    if head is None:
        return out
    if head not in {"top", "bottom"}:
        raise ValueError(f"head must be 'top' or 'bottom', got {head!r}")
    sink = entry["head_h"] + 0.3
    if sink >= float(bbox.max.Z - bbox.min.Z):
        raise ValueError(f"The part is too thin to sink an {size} head ({sink:g} mm)")
    if head == "top":
        return hole(out, entry["counterbore"], x, y, z=float(bbox.max.Z) - sink)
    return hole(out, entry["counterbore"], x, y, depth=sink)


def nut_pocket(part, size: str, x: float, y: float, *, z: float, depth: float | None = None):
    """Vertical six-sided pocket for a metric nut, from height z upward (default: as deep as the nut)."""
    from .hardware import hex_corner_diameter, nut_across_flats, nut_pocket_depth

    b = _b123d()
    depth = _number(depth, "depth") if depth is not None else nut_pocket_depth(size)
    radius = hex_corner_diameter(nut_across_flats(size)) / 2.0
    corners = [(radius * math.cos(math.radians(60 * i)), radius * math.sin(math.radians(60 * i)), 0) for i in range(6)]
    cutter = b.extrude(b.Face(b.Wire.make_polygon(corners, close=True)), amount=depth, dir=(0, 0, 1))
    return part - _translate(cutter, _number(x, "x", positive=False), _number(y, "y", positive=False), _number(z, "z", positive=False))


def traced(path: str | Path, *, gap: float = 0.5):
    """Outline from `3dps trace photo` as a shapely polygon, gap mm larger all round.

    Cut a pocket with it: part - at(flat(traced("pliers.outline.json"), 12), x, y, z).
    """
    from .trace import load_outline

    return load_outline(path)[1].buffer(_number(gap, "gap", allow_zero=True))


def export_assembled(pieces: dict[str, Any], folder: str | Path) -> list[Path]:
    """One STL per part in its assembled position, for `3dps fit` and `3dps verify --assembled`.

    pieces maps names to shapes that are already placed as they will be used.
    """
    return [export_part(shape, Path(folder) / f"{name}.stl", do_seat=False) for name, shape in pieces.items()]


def teardrop_hole(
    part,
    diameter: float,
    x: float,
    y: float,
    *,
    z: float | None = None,
    axis: str = "y",
    length: float | None = None,
):
    """Horizontal teardrop hole (45-degree roof), all the way through or length mm long.

    With length the hole starts at the given x, y and runs along +Y or +X.

    axis='y' cuts along Y (roof on +Z); axis='x' cuts along X (roof on +Z).
    x,y locate the hole axis in plan; z is the axis height (defaults to mid-height).
    """
    diameter = _number(diameter, "diameter")
    x = _number(x, "x", positive=False)
    y = _number(y, "y", positive=False)
    axis_low = str(axis).lower()
    if axis_low not in {"x", "y"}:
        raise ValueError("axis must be 'x' or 'y'")
    b = _b123d()
    bbox = part.bounding_box()
    zmin, zmax = float(bbox.min.Z), float(bbox.max.Z)
    if z is None:
        z = (zmin + zmax) / 2.0
    else:
        z = _number(z, "z", positive=False)
    r = diameter / 2.0
    roof = r * (2.0 ** 0.5)
    q = r / (2.0 ** 0.5)
    with b.BuildSketch(b.Plane.XZ) as sk:
        b.Circle(r)
        b.Polygon((-q, 0.0), (q, 0.0), (q, q), (0.0, roof), (-q, q), align=None)
    through = length is None
    if through:
        low, high = (bbox.min.Y, bbox.max.Y) if axis_low == "y" else (bbox.min.X, bbox.max.X)
        length = float(high) - float(low) + 4.0
    else:
        length = _number(length, "length")
    with b.BuildPart() as bp:
        b.extrude(sk.sketch, amount=length)
    cutter = bp.part
    if axis_low == "y":
        cutter = _translate(cutter, x, y + (length / 2.0 if through else length), z)
    else:
        cutter = cutter.rotate(b.Axis.Z, 90)
        cutter = _translate(cutter, x - (length / 2.0 if through else 0.0), y, z)
    return part - cutter


def tray(inner_x: float, inner_y: float, inner_z: float, *, wall: float = 2.0, floor: float = 1.5, lip: float = 0.0):
    """Open-top box/tray with outer bottom on Z=0."""
    inner_x = _number(inner_x, "inner_x")
    inner_y = _number(inner_y, "inner_y")
    inner_z = _number(inner_z, "inner_z")
    wall = _number(wall, "wall")
    floor = _number(floor, "floor")
    lip = _number(lip, "lip", allow_zero=True)
    outer_x = inner_x + 2 * wall
    outer_y = inner_y + 2 * wall
    outer = box(outer_x, outer_y, inner_z + floor)
    cavity = _translate(box(inner_x, inner_y, inner_z + 1.0), wall, wall, floor)
    result = outer - cavity
    if lip > 0:
        # ring around the top rim: outer (outer + 2*lip), cutout = outer;
        # overlap the rim into the wall by 0.2 mm so the union fuses into one solid.
        rim_h = lip + 0.2
        rim = box(outer_x + 2 * lip, outer_y + 2 * lip, rim_h)
        rim = rim - _translate(box(outer_x, outer_y, rim_h + 2.0), lip, lip, -1.0)
        rim = _translate(rim, -lip, -lip, inner_z + floor - 0.2)
        result = result + rim
    return result


def tray_lid(
    inner_x: float,
    inner_y: float,
    *,
    wall: float = 2.0,
    thickness: float = 2.0,
    clearance: float = 0.25,
    lip_height: float = 3.0,
    tray_wall: float = 2.0,
):
    """Slip-on lid for tray(), returned in print orientation (cap on bed, skirt up).

    inner_x/inner_y are the tray's inner dimensions; tray_wall matches tray(wall=...).
    After printing, flip the lid over to place it on the tray.
    """
    inner_x = _number(inner_x, "inner_x")
    inner_y = _number(inner_y, "inner_y")
    wall = _number(wall, "wall")
    thickness = _number(thickness, "thickness")
    clearance = _number(clearance, "clearance", allow_zero=True)
    lip_height = _number(lip_height, "lip_height")
    tray_wall = _number(tray_wall, "tray_wall")
    tray_outer_x = inner_x + 2 * tray_wall
    tray_outer_y = inner_y + 2 * tray_wall
    cavity_x = tray_outer_x + 2 * clearance
    cavity_y = tray_outer_y + 2 * clearance
    total_x = cavity_x + 2 * wall
    total_y = cavity_y + 2 * wall
    cap = box(total_x, total_y, thickness)  # sits on the bed
    ring = box(total_x, total_y, lip_height)
    ring = ring - _translate(box(cavity_x, cavity_y, lip_height + 2.0), wall, wall, -1.0)
    ring = _translate(ring, 0, 0, thickness - 0.2)  # slight overlap with cap
    return cap + ring


def bracket_plate(length: float, width: float, thickness: float, *, hole_d: float = 3.4, holes: list[tuple[float, float]] | None = None):
    """Flat mounting plate with optional corner/through holes."""
    length = _number(length, "length")
    width = _number(width, "width")
    thickness = _number(thickness, "thickness")
    hole_d = _number(hole_d, "hole_d")
    if holes is None:
        margin = max(thickness * 2, 6.0)
        holes = [(margin, margin), (length - margin, margin), (margin, width - margin), (length - margin, width - margin)]
    radius = hole_d / 2.0
    part = box(length, width, thickness)
    for x, y in holes:
        x = _number(x, "hole x", allow_zero=True)
        y = _number(y, "hole y", allow_zero=True)
        if not (radius < x < length - radius and radius < y < width - radius):
            raise ValueError(
                f"hole at ({x}, {y}) with diameter {hole_d} does not fit inside plate {length}x{width}"
            )
        part = hole(part, hole_d, x, y)
    return part


def l_bracket(length: float, height: float, width: float, thickness: float, *, hole_d: float = 3.4, two_holes: bool = True):
    """L-bracket that prints base-down without supports.

    The base gets one or two round holes, the upright one teardrop hole.
    """
    length = _number(length, "length")
    height = _number(height, "height")
    width = _number(width, "width")
    thickness = _number(thickness, "thickness")
    hole_d = _number(hole_d, "hole_d")
    if height <= thickness:
        raise ValueError("height must be greater than thickness")
    radius = hole_d / 2.0
    if not (radius < width - radius and radius < length - radius and radius < height):
        raise ValueError("hole diameter does not fit the L-bracket dimensions")
    base = box(length, width, thickness)
    upright = box(thickness, width, height - thickness * 0.8)
    upright = _translate(upright, 0, 0, thickness * 0.8)
    part = base + upright
    margin = max(thickness + 5.0, 8.0)
    xs = [margin, length - margin] if two_holes else [margin]
    for x in xs:
        if not (radius < x < length - radius):
            raise ValueError("hole position does not fit the base leg")
        part = hole(part, hole_d, x, width / 2.0)
    zs = [thickness + (height - thickness) / 2.0] if two_holes else [thickness + (height - thickness) * 0.6]
    for z in zs:
        # The teardrop roof peaks at radius * sqrt(2) above the hole centre.
        if not (thickness + radius <= z < height - radius * 2.0**0.5):
            raise ValueError("hole position does not fit the upright leg")
        part = teardrop_hole(part, hole_d, thickness / 2.0, width / 2.0, z=z, axis="x")
    return part


def seat(shape):
    """Translate a part so its lowest point sits on Z=0 and XY min at 0."""
    if _is_mesh(shape):
        return at(shape, *(-float(v) for v in shape.bounds[0]))
    bbox = shape.bounding_box()
    return _translate(shape, -float(bbox.min.X), -float(bbox.min.Y), -float(bbox.min.Z))


def bounding_box_mm(shape) -> dict[str, Any]:
    bbox = shape.bounding_box()
    return {
        "min": [round(float(bbox.min.X), 3), round(float(bbox.min.Y), 3), round(float(bbox.min.Z), 3)],
        "max": [round(float(bbox.max.X), 3), round(float(bbox.max.Y), 3), round(float(bbox.max.Z), 3)],
        "size": [
            round(float(bbox.max.X - bbox.min.X), 3),
            round(float(bbox.max.Y - bbox.min.Y), 3),
            round(float(bbox.max.Z - bbox.min.Z), 3),
        ],
    }


def export_part(shape, path: str | Path, *, fmt: str | None = None, do_seat: bool = True) -> Path:
    """Export to STL or STEP. Default: STL, print-oriented, seated at Z=0.

    STEP keeps the B-rep and is not seated (preserves CAD coordinates unless do_seat).
    Explicit `fmt` must agree with the file suffix.
    """
    p = Path(path)
    suffix = p.suffix.lstrip(".").lower()
    canonical_suffix = {"stp": "step"}.get(suffix, suffix)
    if fmt is not None:
        requested = str(fmt).strip().lower().lstrip(".")
        canonical_fmt = {"stp": "step"}.get(requested, requested)
        if canonical_fmt not in {"stl", "step"}:
            raise ValueError(f"Unsupported export format {fmt!r}; use stl or step")
        if suffix and canonical_suffix != canonical_fmt:
            raise ValueError(f"Export format {fmt!r} conflicts with file suffix {p.suffix!r}")
        target = canonical_fmt
    else:
        if canonical_suffix not in {"stl", "step"}:
            raise ValueError(f"Unsupported export format {p.suffix!r}; use .stl, .step or .stp")
        target = canonical_suffix
    b = _b123d()
    out_shape = seat(shape) if do_seat else shape
    p.parent.mkdir(parents=True, exist_ok=True)
    if _is_mesh(shape):
        if target != "stl":
            raise ValueError("A mesh can only be exported as STL")
        out_shape.export(str(p))
        return p
    if target == "stl":
        from .mesh import load_mesh

        b.export_stl(out_shape, str(p))
        mesh = load_mesh(p)
        if mesh.metadata.get("slivers_removed"):
            mesh.export(str(p))
    else:
        b.export_step(out_shape, str(p))
    return p


def check_export(path: str | Path) -> dict[str, Any]:
    """The few facts worth a look right after export; `3dps verify` checks the rest."""
    from .mesh import analyze_mesh, load_mesh

    facts = analyze_mesh(load_mesh(path))
    keys = ("watertight", "extents_mm", "volume_mm3", "body_count", "bed_contact_area_mm2")
    return {**{k: facts[k] for k in keys}, "overhang_mm2": facts["overhang"]["area_mm2"]}


__all__ = [
    "at",
    "box",
    "cylinder",
    "tube",
    "prism",
    "vase",
    "fit_gauge",
    "cable",
    "flat",
    "turned",
    "as_mesh",
    "hole",
    "clearance_hole",
    "screw_hole",
    "nut_pocket",
    "traced",
    "export_assembled",
    "teardrop_hole",
    "tray",
    "tray_lid",
    "bracket_plate",
    "l_bracket",
    "seat",
    "bounding_box_mm",
    "export_part",
    "check_export",
]
