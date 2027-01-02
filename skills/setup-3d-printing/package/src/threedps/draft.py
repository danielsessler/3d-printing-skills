"""Pictures of rough ideas and drafts, made before anything is built or checked.

draw_ideas() compares different solutions in one picture. draw_draft() shows the
chosen one in use, cut open, with marked sizes, and as a 3D view to turn around.
Shapes can be build123d objects, trimesh meshes or model files.
"""

from __future__ import annotations

import html
import json
import textwrap
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .preview import _basis
from .timeline import _draw, _font, _plain

NOTICE = "DRAFT — NOT VERIFIED"
FRONTS = ("-y", "+y", "-x", "+x")
MAX_IDEAS = 4

_PART = (240, 120, 40)
_AROUND = ((112, 128, 150), (212, 216, 222), (150, 172, 160), (188, 172, 202))
_KNOWN, _GUESS = "#1f3a8a", "#c81e1e"
_SMALL, _GAP, _MARGIN = 240, 12, 16
_BIG = 2 * _SMALL + _GAP
_MAX_FACES = 60_000
_MAX_FACES_3D = 24_000


@dataclass
class Idea:
    """One rough solution for the idea picture."""

    name: str
    part: Any
    note: str = ""
    around: Mapping[str, Any] = field(default_factory=dict)


@dataclass
class Mark:
    """A size drawn into the draft between two points; guesses are shown in red.

    It appears in the cut when there is one. in_use puts it into the "in use"
    picture instead, for sizes that reach beyond the part.
    """

    start: tuple[float, float, float]
    end: tuple[float, float, float]
    text: str = ""
    guess: bool = False
    in_use: bool = False

    @property
    def label(self) -> str:
        length = float(np.linalg.norm(np.subtract(self.end, self.start)))
        return f"{length:.1f} mm {self.text}".strip() + (" (guess)" if self.guess else "")


def _mesh(shape: Any):
    """Any supported shape as one mesh in mm."""
    import trimesh

    from .mesh import load_mesh

    if isinstance(shape, (str, Path)):
        return load_mesh(shape)
    if isinstance(shape, trimesh.Trimesh):
        return shape.copy()
    if isinstance(shape, (list, tuple)):
        return trimesh.util.concatenate([_mesh(s) for s in shape])
    if hasattr(shape, "tessellate"):
        points, triangles = shape.tessellate(0.1, 0.3)
        mesh = trimesh.Trimesh([(p.X, p.Y, p.Z) for p in points], triangles)
        if len(mesh.faces):
            return mesh
    raise ValueError(f"Cannot draw {type(shape).__name__}: pass a build123d solid, a trimesh mesh or a model file")


def _lighter(mesh, max_faces: int):
    """Coarser copy with at most max_faces when possible, otherwise the best attempt."""
    import manifold3d
    import trimesh

    if len(mesh.faces) <= min(max_faces, 3000) or not mesh.is_volume:
        return mesh
    solid = manifold3d.Manifold(
        manifold3d.Mesh(np.asarray(mesh.vertices, dtype=np.float32), np.asarray(mesh.faces, dtype=np.uint32))
    )
    if solid.status() != manifold3d.Error.NoError:
        return mesh
    best = mesh
    for tolerance in (0.02, 0.1, 0.3):
        raw = solid.simplify(tolerance).to_mesh()
        best = trimesh.Trimesh(np.asarray(raw.vert_properties)[:, :3], np.asarray(raw.tri_verts))
        if len(best.faces) <= max_faces:
            break
    return best


def _drawable(shape: Any):
    mesh = _lighter(_mesh(shape), _MAX_FACES)
    if len(mesh.faces) > _MAX_FACES:
        raise ValueError("Model is too detailed to draw; use a simpler draft shape.")
    return mesh


def _directions(front: str) -> dict[str, np.ndarray]:
    """Viewing directions, turned so that the side the user looks at comes first."""
    if front not in FRONTS:
        raise ValueError(f"front must be one of {', '.join(FRONTS)}, got {front!r}")
    sign, axis = (-1.0 if front[0] == "-" else 1.0), "xy".index(front[1])
    ahead = np.zeros(3)
    ahead[axis] = sign
    side = np.cross([0.0, 0.0, 1.0], ahead)
    up = np.array([0.0, 0.0, 1.0])
    return {
        "front, from above": 1.2 * ahead + 0.9 * side + 0.9 * up,
        "back, from above": -1.2 * ahead - 0.9 * side + 0.9 * up,
        "front, from below": 1.2 * ahead + 0.9 * side - 0.9 * up,
        "back, from below": -1.2 * ahead - 0.9 * side - 0.9 * up,
    }


def _room_for(mesh, marks: list[Mark]):
    """Mesh whose outline also covers the marks, so that pictures zoom out to show them."""
    import trimesh

    if not marks:
        return mesh
    ends = [point for mark in marks for point in (mark.start, mark.end)]
    return trimesh.Trimesh(np.vstack([mesh.vertices, ends]), mesh.faces, process=False)


def _placer(mesh, direction: np.ndarray, size: int, scale: float):
    """Function that maps points to where _draw puts them in a tile."""
    right, up, _ = _basis(direction, np.array([0.0, 0.0, 1.0]))
    x, y = mesh.vertices @ right, mesh.vertices @ up
    cx, cy = (x.min() + x.max()) / 2, (y.min() + y.max()) / 2
    return lambda p: (size / 2 + (np.asarray(p) @ right - cx) * scale, size / 2 - (np.asarray(p) @ up - cy) * scale)


def _span(mesh, direction: np.ndarray) -> float:
    right, up, _ = _basis(direction, np.array([0.0, 0.0, 1.0]))
    return float(max(np.ptp(mesh.vertices @ right), np.ptp(mesh.vertices @ up), 1e-6))


def _scene(part, around: list[Any]):
    """Part and its surroundings as one mesh with a colour per face."""
    import trimesh

    items = [(part, _PART), *((m, _AROUND[i % len(_AROUND)]) for i, m in enumerate(around))]
    colors = np.vstack([np.tile(np.array(c, dtype=float), (len(m.faces), 1)) for m, c in items])
    return trimesh.util.concatenate([m for m, _ in items]), colors


def _view(mesh, colors: np.ndarray, direction: np.ndarray, size: int, scale: float):
    from PIL import Image

    return Image.fromarray(_draw(mesh, colors, direction, scale, size=size))


def _part_colors(mesh) -> np.ndarray:
    return np.tile(np.array(_PART, dtype=float), (len(mesh.faces), 1))


def _parse_cut(cut: tuple[str, float], part, front: str) -> tuple[np.ndarray, float]:
    """Direction the cut is looked at from, and its position along that axis."""
    axis, position = str(cut[0]).lower(), float(cut[1])
    if axis not in ("x", "y", "z"):
        raise ValueError(f"cut must name the axis x, y or z, got {cut[0]!r}")
    index = "xyz".index(axis)
    low, high = (float(v) for v in part.bounds[:, index])
    if not low < position < high:
        raise ValueError(f"The cut at {axis}={position:g} misses the part, which spans {axis}={low:g} to {high:g} mm")
    direction = np.zeros(3)
    direction[index] = -1.0 if front == f"-{axis}" or (axis == "y" and front[1] == "x") else 1.0
    return direction, position


def _section(mesh, axis: int, position: float, right: np.ndarray, up: np.ndarray):
    """Filled outline of a cut through the mesh, in picture coordinates (mm)."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    origin, normal = np.zeros(3), np.zeros(3)
    # A hair off the requested plane, so a cut along a flat face still has an outline.
    origin[axis], normal[axis] = position + 1e-4, 1.0
    shapes = []
    for body in mesh.split(only_watertight=False) or [mesh]:
        outline = body.section(plane_origin=origin, plane_normal=normal)
        if outline is None:
            continue
        shape = Polygon()
        for loop in outline.discrete:
            if len(loop) >= 4:
                shape = shape.symmetric_difference(Polygon(np.column_stack([loop @ right, loop @ up])).buffer(0))
        shapes.append(shape)
    return unary_union(shapes)


def _cut_tile(part, around: list[Any], cut: tuple[str, float], front: str, size: int, marks: list[Mark] | None = None):
    """Picture of the part cut open, plus a function that maps points onto it."""
    from PIL import Image, ImageDraw

    direction, position = _parse_cut(cut, part, front)
    axis = int(np.argmax(np.abs(direction)))
    hint = np.array([0.0, 1.0, 0.0]) if axis == 2 else np.array([0.0, 0.0, 1.0])
    right, up, _ = _basis(direction, hint)
    outline = _room_for(part, marks or []).vertices
    x, y = outline @ right, outline @ up
    middle = ((x.min() + x.max()) / 2, (y.min() + y.max()) / 2)
    scale = size * 0.74 / max(np.ptp(x), np.ptp(y), 1e-6)

    def place(point: Any) -> tuple[float, float]:
        point = np.asarray(point, dtype=float)
        return size / 2 + (point @ right - middle[0]) * scale, size / 2 - (point @ up - middle[1]) * scale

    big = Image.new("RGB", (size * 2, size * 2), (247, 248, 250))
    pen = ImageDraw.Draw(big)
    layers = [(m, _AROUND[i % len(_AROUND)]) for i, m in enumerate(around)]
    for mesh, color in [*layers, (part, _PART)]:
        shape = _section(mesh, axis, position, right, up)
        for polygon in getattr(shape, "geoms", [shape]):
            if polygon.is_empty:
                continue
            rings = [
                [(size + (u - middle[0]) * scale * 2, size - (v - middle[1]) * scale * 2) for u, v in ring.coords]
                for ring in (polygon.exterior, *polygon.interiors)
            ]
            mask = Image.new("L", big.size, 0)
            stencil = ImageDraw.Draw(mask)
            stencil.polygon(rings[0], fill=255)
            for hole in rings[1:]:
                stencil.polygon(hole, fill=0)
            big.paste(color, mask=mask)
            for ring in rings:
                pen.line(ring, fill=(52, 58, 68), width=2)
    return big.resize((size, size), Image.LANCZOS), place


def _caption(pen, x: float, y: float, text: str) -> None:
    pen.text((x + 8, y + 6), _plain(text), font=_font(11), fill="#666666", stroke_width=3, stroke_fill="#f7f8fa")


def _overlap(a: tuple, b: tuple) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def _draw_marks(tile, marks: list[Mark], place) -> None:
    from PIL import ImageDraw

    pen, font = ImageDraw.Draw(tile), _font(14)
    lines = [(np.array(place(m.start)), np.array(place(m.end))) for m in marks]
    # Labels keep clear of the tile's caption, all lines and each other.
    taken = [(0, 0, 130, 24)]
    taken += [(*(np.minimum(a, b) - 6), *(np.maximum(a, b) + 6)) for a, b in lines]
    for mark, (a, b) in zip(marks, lines):
        color = _GUESS if mark.guess else _KNOWN
        along = b - a
        length = float(np.linalg.norm(along))
        across = np.array([-along[1], along[0]]) / length * 5 if length > 1e-6 else np.array([0.0, 5.0])
        pen.line([tuple(a), tuple(b)], fill=color, width=3)
        for end in (a, b):
            pen.line([tuple(end - across), tuple(end + across)], fill=color, width=3)
        text = _plain(mark.label)
        width, height = pen.textlength(text, font=font), 18
        (left, top), (right, bottom) = np.minimum(a, b), np.maximum(a, b)
        x, y = (left + right) / 2, (top + bottom) / 2
        beside = [(right + 10, y - 9), (left - 10 - width, y - 9)]
        stacked = [(x - width / 2, top - 26), (x - width / 2, bottom + 8)]
        spots = beside + stacked if abs(along[1]) > abs(along[0]) else stacked + beside
        spots += [(sx, sy + shift) for shift in (22, -22, 44, -44) for sx, sy in spots]
        boxes = []
        for sx, sy in spots:
            sx = min(max(sx, 4), max(tile.width - width - 4, 4))
            sy = min(max(sy, 4), tile.height - height - 4)
            boxes.append((sx, sy, sx + width, sy + height))
        box = min(boxes, key=lambda candidate: sum(_overlap(candidate, other) for other in taken))
        taken.append(box)
        pen.text(box[:2], text, font=font, fill=color, stroke_width=3, stroke_fill="white")


def _size_text(mesh) -> str:
    return " × ".join(f"{v:.0f}" for v in mesh.extents) + " mm"


def _output(folder: str | Path) -> Path:
    from .paths import prepare_output_dir

    return prepare_output_dir(Path(folder))


def draw_ideas(
    folder: str | Path, ideas: list[Idea], *, title: str = "Ideas", front: str = "-y", below: bool = False
) -> dict[str, str]:
    """Write ideas.jpg: every idea alone and, when it has surroundings, in use.

    below looks up from underneath, for parts under a desk, shelf or ceiling.
    """
    from PIL import Image, ImageDraw

    if not 2 <= len(ideas) <= MAX_IDEAS:
        raise ValueError(f"Compare 2 to {MAX_IDEAS} ideas, got {len(ideas)}; for a single solution use draw_draft")
    direction = _directions(front)["front, from below" if below else "front, from above"]
    parts = [_drawable(i.part) for i in ideas]
    scenes = [
        _scene(part, [_drawable(s) for s in idea.around.values()]) if idea.around else None
        for part, idea in zip(parts, ideas)
    ]
    size = _SMALL if len(ideas) == 4 else 324
    # One scale per row, so the ideas can be compared by eye.
    part_scale = (size - 30) / max(_span(p, direction) for p in parts)
    used = [s for s in scenes if s]
    scene_scale = (size - 24) / max(_span(m, direction) for m, _ in used) if used else 1.0

    notes = [textwrap.wrap(_plain(i.note), size // 7) for i in ideas]
    caption = 46 + 16 * max(len(n) for n in notes)
    width = 2 * _MARGIN + len(ideas) * (size + _GAP) - _GAP
    height = 62 + caption + size + (_GAP + size if used else 0) + _MARGIN
    canvas = Image.new("RGB", (width, height), "white")
    pen = ImageDraw.Draw(canvas)
    legend = "orange = printed" + (" · grey = simple stand-ins for the things around it" if used else "")
    pen.text((_MARGIN, 10), _plain(title), font=_font(19), fill="#111111")
    pen.text((_MARGIN, 35), _plain(f"ROUGH IDEAS — NOT VERIFIED · {legend}"), font=_font(12), fill="#555555")
    for i, idea in enumerate(ideas):
        x, y = _MARGIN + i * (size + _GAP), 62
        pen.text((x, y), _plain(f"{chr(65 + i)}  {idea.name}"), font=_font(16), fill="#111111")
        pen.text((x, y + 22), _plain(_size_text(parts[i])), font=_font(12), fill="#777777")
        for n, line in enumerate(notes[i]):
            pen.text((x, y + 39 + 16 * n), line, font=_font(12), fill="#333333")
        y += caption
        canvas.paste(_view(parts[i], _part_colors(parts[i]), direction, size, part_scale), (x, y))
        if scenes[i]:
            y += size + _GAP
            canvas.paste(_view(*scenes[i], direction, size, scene_scale), (x, y))
            _caption(pen, x, y, "in use")
    out = _output(folder) / "ideas.jpg"
    canvas.save(out, quality=90)
    return {"jpg": str(out)}


def draw_draft(
    folder: str | Path,
    part: Any,
    *,
    title: str = "Draft",
    around: Mapping[str, Any] | None = None,
    cut: tuple[str, float] | None = None,
    marks: list[Mark] | None = None,
    front: str = "-y",
    below: bool = False,
    view_3d: bool = True,
) -> dict[str, str | None]:
    """Write draft.jpg and draft.html for the draft approval. Runs no checks.

    below shows the part in use from underneath, for parts under a desk or shelf.
    """
    from PIL import Image, ImageDraw

    views = _directions(front)
    main_name = "front, from below" if below else "front, from above"
    main = views[main_name]
    mesh = _drawable(part)
    names = list(around or {})
    stand_ins = [_drawable(s) for s in (around or {}).values()]
    marks = list(marks or [])
    if any(m.in_use for m in marks) and not stand_ins:
        raise ValueError("A mark with in_use=True needs something in around")
    near, wide_marks = [m for m in marks if not m.in_use], [m for m in marks if m.in_use]

    big: list[tuple[str, Any]] = []
    if stand_ins:
        scene, colors = _scene(mesh, stand_ins)
        scene = _room_for(scene, wide_marks)
        scale = (_BIG - 30) / _span(scene, main)
        tile = _view(scene, colors, main, _BIG, scale)
        _draw_marks(tile, wide_marks, _placer(scene, main, _BIG, scale))
        big.append(("in use", tile))
    if cut:
        tile, place = _cut_tile(mesh, stand_ins, cut, front, _BIG, near)
        _draw_marks(tile, near, place)
        big.append(("cut open", tile))

    size = _SMALL if big else _BIG
    shown = mesh if cut else _room_for(mesh, near)
    scale = (size - 30) / max(_span(shown, d) for d in views.values())
    small = [(name, _view(shown, _part_colors(mesh), d, size, scale)) for name, d in views.items()]
    if near and not cut:
        _draw_marks(dict(small)[main_name], near, _placer(shown, main, size, scale))

    step, wide = _SMALL + _GAP, _BIG + _GAP
    if len(big) == 2:
        spots = [(0, 0), (wide, 0), *((i * step, wide) for i in range(4))]
        height = wide + _SMALL
    elif big:
        spots = [(0, 0), *((wide + (i % 2) * step, (i // 2) * step) for i in range(4))]
        height = _BIG
    else:
        spots = [((i % 2) * wide, (i // 2) * wide) for i in range(4)]
        height = wide + _BIG

    top = 62
    canvas = Image.new("RGB", (2 * _MARGIN + wide + _BIG, top + height + _MARGIN), "white")
    pen = ImageDraw.Draw(canvas)
    legend = [NOTICE, _size_text(mesh)]
    if names:
        legend.append(f"orange = printed, other colours = stand-ins ({', '.join(names)})")
    if any(m.guess for m in marks):
        legend.append("red = guess, please check")
    pen.text((_MARGIN, 10), _plain(title), font=_font(19), fill="#111111")
    pen.text((_MARGIN, 35), _plain(" · ".join(legend)), font=_font(12), fill="#555555")
    for (x, y), (name, tile) in zip(spots, [*big, *small]):
        canvas.paste(tile, (_MARGIN + x, top + y))
        _caption(pen, _MARGIN + x, top + y, name)

    out = _output(folder)
    jpg, page = out / "draft.jpg", out / "draft.html"
    canvas.save(jpg, quality=90)
    page.unlink(missing_ok=True)
    if view_3d:
        items = [("Printed part", mesh, _PART)]
        items += [(n, m, _AROUND[i % len(_AROUND)]) for i, (n, m) in enumerate(zip(names, stand_ins))]
        written = _write_3d(page, title, items, main, cut)
    return {"jpg": str(jpg), "html": str(page) if view_3d and written else None}


def _write_3d(page: Path, title: str, items: list[tuple[str, Any, tuple]], direction: np.ndarray, cut) -> bool:
    """Self-contained page with a turnable model. False when the model is too detailed."""
    import base64

    share = _MAX_FACES_3D // len(items)
    meshes = [(name, _lighter(mesh, share), color) for name, mesh, color in items]
    if sum(len(m.faces) for _, m, _ in meshes) > 2 * _MAX_FACES_3D or any(len(m.vertices) > 65_535 for _, m, _ in meshes):
        return False
    bounds = np.array([m.bounds for _, m, _ in meshes])
    low, high = bounds[:, 0].min(axis=0), bounds[:, 1].max(axis=0)
    center, half = (low + high) / 2, float((high - low).max()) / 2 or 1.0

    def packed(values: np.ndarray, kind: str) -> str:
        return base64.b64encode(np.ascontiguousarray(values, dtype=kind).tobytes()).decode()

    data = []
    for name, mesh, color in meshes:
        sharp = mesh.face_adjacency_edges[mesh.face_adjacency_angles > np.radians(25)]
        data.append(
            {
                "name": name,
                "color": [round(c / 255, 3) for c in color],
                "points": packed(np.round((mesh.vertices - center) / half * 32767), "<i2"),
                "faces": packed(mesh.faces, "<u2"),
                "edges": packed(sharp, "<u2"),
            }
        )
    d = direction / np.linalg.norm(direction)
    scene = {
        "items": data,
        "yaw": float(np.arctan2(d[1], d[0])),
        "pitch": float(np.arcsin(d[2])),
        "radius": float(np.linalg.norm(high - low) / 2 / half),
        "cut": None,
    }
    if cut:
        axis = "xyz".index(str(cut[0]).lower())
        # Remove the half nearest to the first view, so the cut faces the user.
        keep = -1.0 if d[axis] >= 0 else 1.0
        scene["cut"] = {"axis": axis, "keep": keep, "at": (float(cut[1]) - float(center[axis])) / half}
    payload = json.dumps(scene).replace("</", "<\\/")
    template = (Path(__file__).parent / "data" / "draft_view.html").read_text(encoding="utf-8")
    page.write_text(
        template.replace("__TITLE__", html.escape(title)).replace("__NOTICE__", NOTICE).replace("__SCENE__", payload),
        encoding="utf-8",
    )
    return True
