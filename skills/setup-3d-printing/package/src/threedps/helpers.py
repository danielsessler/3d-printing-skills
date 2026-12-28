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


def at(shape, x: float = 0.0, y: float = 0.0, z: float = 0.0):
    """Translate a shape (wrapper around build123d.Pos)."""
    x = _number(x, "x", positive=False)
    y = _number(y, "y", positive=False)
    z = _number(z, "z", positive=False)
    return _translate(shape, x, y, z)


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


def teardrop_hole(
    part,
    diameter: float,
    x: float,
    y: float,
    *,
    z: float | None = None,
    axis: str = "y",
):
    """Horizontal teardrop hole (45-degree roof) through a wall.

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
    length = (float(bbox.max.Y) - float(bbox.min.Y)) + 4.0 if axis_low == "y" else (float(bbox.max.X) - float(bbox.min.X)) + 4.0
    with b.BuildPart() as bp:
        b.extrude(sk.sketch, amount=length)
    cutter = bp.part
    if axis_low == "y":
        cutter = _translate(cutter, x, y + (length / 2.0), z)
    else:
        cutter = cutter.rotate(b.Axis.Z, 90)
        cutter = _translate(cutter, x - (length / 2.0), y, z)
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
    """Quick watertight/bounds check of an exported STL using the 3dps engine."""
    from .mesh import analyze_mesh, load_mesh

    mesh = load_mesh(path)
    return analyze_mesh(mesh)


__all__ = [
    "at",
    "box",
    "cylinder",
    "tube",
    "hole",
    "clearance_hole",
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
