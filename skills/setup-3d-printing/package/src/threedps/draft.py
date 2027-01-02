"""Pictures of rough ideas and drafts, made before anything is built or checked.

draw_ideas() compares different solutions in one picture. draw_draft() shows the
chosen one in use, cut open, with marked sizes, and as a 3D view to turn around.
Shapes can be build123d objects, trimesh meshes or model files. A part printed in
several pieces is a mapping such as {"body": body, "lid": lid}.
"""

from __future__ import annotations

import html
import json
import re
import textwrap
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .helpers import as_mesh
from .preview import _basis
from .printability import describe, rate
from .timeline import _draw, _font, _lighter, _plain

NOTICE = "DRAFT — NOT VERIFIED"
FRONTS = ("-y", "+y", "-x", "+x")
# How the main pictures look at the part, and the name of that view.
VIEWS = {
    "above": "front, from above",
    "below": "front, from below",
    "straight": "straight from the front",
    "top": "straight from the top",
}
MAX_IDEAS = 4

_PRINTED = ((240, 120, 40), (252, 190, 110), (186, 76, 24), (250, 214, 160))
_BOUGHT = ((38, 148, 140), (120, 190, 120))
_AROUND = ((112, 128, 150), (206, 211, 219), (178, 160, 196), (196, 186, 160), (150, 184, 208), (214, 178, 184))
_KNOWN, _GUESS = "#1f3a8a", "#c81e1e"
_RATING = {"easy": "#15803d", "needs care": "#b45309", "hard": "#c81e1e"}
_SMALL, _GAP, _MARGIN = 240, 12, 16
_BIG = 2 * _SMALL + _GAP
_MAX_FACES = 60_000
_TOO_MANY_FACES = 400_000
_MAX_FACES_3D = 24_000
_OVERLAP_MM3 = 50.0


@dataclass
class Idea:
    """One rough solution for the idea picture, which adds the letters A to D by itself.

    bought are the things to buy that belong to the solution, such as a board or
    a tube; around are stand-ins for what it is used with. cut adds a picture cut
    open there, for ideas that differ on the inside.
    """

    name: str
    part: Any
    note: str = ""
    around: Mapping[str, Any] = field(default_factory=dict)
    bought: Mapping[str, Any] = field(default_factory=dict)
    cut: tuple[str, float] | None = None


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


def _drawable(shape: Any, name: str = ""):
    mesh = _lighter(as_mesh(shape), _MAX_FACES)
    if len(mesh.faces) > _TOO_MANY_FACES:
        raise ValueError(
            f"{name or 'The part'} is too detailed to draw: {len(mesh.faces):,} triangles, the limit is {_TOO_MANY_FACES:,}. "
            "Use fewer steps or copies."
        )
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
        "straight from the front": ahead,
        "front, from below": 1.2 * ahead + 0.9 * side - 0.9 * up,
    }


def _main_direction(front: str, view: str) -> np.ndarray:
    if view not in VIEWS:
        raise ValueError(f"view must be one of {', '.join(VIEWS)}, got {view!r}")
    if view == "top":
        # A hair towards the front, so that the front is at the bottom of the picture.
        return np.array([0.0, 0.0, 1.0]) + 1e-4 * _directions(front)["straight from the front"]
    return _directions(front)[VIEWS[view]]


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


Layer = tuple[str, Any, tuple[int, int, int]]  # name, mesh, colour


def _named(part: Any) -> Mapping[str, Any]:
    named = part if isinstance(part, Mapping) else {"": part}
    if not named:
        raise ValueError("The part has no pieces")
    return named


def _pieces(part: Any, colors: Mapping[str, tuple[int, int, int]] | None = None) -> list[Layer]:
    """The printed part, or its pieces in different shades."""
    named = _named(part)
    colors = colors or _colors(list(named), [], [])
    return [(name, _drawable(s, name), colors[name]) for name, s in named.items()]


def _whole(pieces: list[Layer]):
    import trimesh

    return pieces[0][1] if len(pieces) == 1 else trimesh.util.concatenate([mesh for _, mesh, _ in pieces])


def _shades(color: str | None) -> list[tuple[int, int, int]]:
    """Shades for the printed pieces, kept away from pure black and white so that the shape shows."""
    from PIL import ImageColor

    if color is None:
        return list(_PRINTED)
    base = np.array(ImageColor.getrgb(color)[:3], dtype=float) / 255 * 170 + 72
    return [tuple(int(v) for v in np.clip(base * f, 30, 250)) for f in (1.0, 0.8, 1.18, 0.65)]


def _colors(
    printed: list[str],
    bought: list[str],
    around: list[str],
    color: str | None = None,
    chosen: Mapping[str, str] | None = None,
) -> dict[str, tuple[int, int, int]]:
    """One colour per name, so the same thing looks the same in every idea."""
    colors: dict[str, tuple[int, int, int]] = {}
    for names, palette in ((printed, _shades(color)), (bought, _BOUGHT), (around, _AROUND)):
        for i, name in enumerate(dict.fromkeys(names)):
            colors.setdefault(name, palette[i % len(palette)])
    for name, color in (chosen or {}).items():
        if name not in colors:
            raise ValueError(f"colors names {name!r}, which is none of: {', '.join(n for n in colors if n)}")
        colors[name] = _shades(color)[0]
    return colors


def _overlaps(pieces: list[Layer], others: list[Layer], *, among_pieces: bool = True) -> list[str]:
    """Things that are drawn inside each other, which is hard to see in a picture.

    Pieces of a rough idea may plug into each other without the gaps worked out.
    """
    import manifold3d

    def solid(mesh):
        if not mesh.is_volume:
            return None
        made = manifold3d.Manifold(
            manifold3d.Mesh(np.asarray(mesh.vertices, dtype=np.float32), np.asarray(mesh.faces, dtype=np.uint32))
        )
        return made if made.status() == manifold3d.Error.NoError else None

    layers = [(name or "the part", solid(mesh)) for name, mesh, _ in [*pieces, *others]]
    found = []
    for i, (name, mine) in enumerate(layers[: len(pieces)]):
        for other, theirs in layers[i + 1 if among_pieces else len(pieces) :]:
            if mine is not None and theirs is not None:
                volume = float((mine ^ theirs).volume())
                if volume > _OVERLAP_MM3:
                    found.append(f"{name} and {other} overlap by {volume / 1000:.1f} cm³")
    return found


def _scene(layers: list[Layer]):
    """Several meshes as one, with a colour per face."""
    import trimesh

    colors = np.vstack([np.tile(np.array(c, dtype=float), (len(m.faces), 1)) for _, m, c in layers])
    return trimesh.util.concatenate([m for _, m, _ in layers]), colors


def _legend(entries: list[tuple[tuple, str]], width: int) -> list[list[tuple]]:
    """Rows of (x, colour, text) that fit into the picture."""
    rows: list[list[tuple]] = [[]]
    x = 0.0
    for color, text in dict.fromkeys(entries):
        text = _plain(text)
        needed = 18 + _font(12).getlength(text) + 16
        if rows[-1] and x + needed > width:
            rows.append([])
            x = 0.0
        rows[-1].append((x, color, text))
        x += needed
    return rows


def _entries(pieces: list[Layer], bought: list[Layer], around: list[Layer]) -> list[tuple[tuple, str]]:
    return [
        *((color, f"{name} (printed)" if name else "printed") for name, _, color in pieces),
        *((color, f"{name} (to buy)") for name, _, color in bought),
        *((color, name) for name, _, color in around),
    ]


def _draw_head(pen, title: str, line: str, rows: list[list[tuple]]) -> None:
    pen.text((_MARGIN, 10), _plain(title), font=_font(19), fill="#111111")
    pen.text((_MARGIN, 35), _plain(line), font=_font(12), fill="#555555")
    for n, row in enumerate(rows):
        for x, color, text in row:
            left, top = _MARGIN + x, 55 + 18 * n
            pen.rectangle((left, top + 2, left + 11, top + 13), fill=color, outline="#555555")
            pen.text((left + 17, top), text, font=_font(12), fill="#333333")


def _view(mesh, colors: np.ndarray, direction: np.ndarray, size: int, scale: float):
    from PIL import Image

    return Image.fromarray(_draw(mesh, colors, direction, scale, size=size))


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


def _cut_plane(part, cut: tuple[str, float], front: str) -> tuple[np.ndarray, float, np.ndarray, np.ndarray]:
    """Viewing direction and position of a cut, and the directions right and up in its picture."""
    direction, position = _parse_cut(cut, part, front)
    axis = int(np.argmax(np.abs(direction)))
    hint = np.array([0.0, 1.0, 0.0]) if axis == 2 else np.array([0.0, 0.0, 1.0])
    right, up, _ = _basis(direction, hint)
    return direction, position, right, up


def _cut_tile(
    part,
    layers: list[Layer],
    cut: tuple[str, float],
    front: str,
    size: int,
    marks: list[Mark] | None = None,
    scale: float | None = None,
    width: int | None = None,
):
    """Layers cut open around the part, later ones on top, plus a function that maps points onto it."""
    from PIL import Image, ImageDraw

    direction, position, right, up = _cut_plane(part, cut, front)
    axis = int(np.argmax(np.abs(direction)))
    outline = _room_for(part, marks or []).vertices
    x, y = outline @ right, outline @ up
    middle = ((x.min() + x.max()) / 2, (y.min() + y.max()) / 2)
    width = width or size
    scale = scale or 0.74 / max(np.ptp(x) / width, np.ptp(y) / size, 1e-6)

    def place(point: Any) -> tuple[float, float]:
        point = np.asarray(point, dtype=float)
        return width / 2 + (point @ right - middle[0]) * scale, size / 2 - (point @ up - middle[1]) * scale

    # What lies behind the cut, in pale colours, so that the cut pieces do not seem to float.
    behind = []
    for name, mesh, color in layers:
        rest = mesh.slice_plane(direction * (position * direction[axis]), -direction)
        if rest is not None and len(rest.faces):
            behind.append((name, rest, color))
    big = Image.new("RGB", (width * 2, size * 2), (247, 248, 250))
    if behind:
        scene, colors = _scene(behind)
        hint = np.array([0.0, 1.0, 0.0]) if axis == 2 else None
        square = max(width, size)
        drawn = _draw(scene, colors, direction, scale, size=square, center=middle, up_hint=hint)
        pale = 247 - (247 - drawn.astype(float)) * 0.28
        left, top = (square - width) // 2, (square - size) // 2
        view = Image.fromarray(pale.astype(np.uint8)).crop((left, top, left + width, top + size))
        big.paste(view.resize(big.size, Image.LANCZOS))
    pen = ImageDraw.Draw(big)
    for _, mesh, color in layers:
        shape = _section(mesh, axis, position, right, up)
        for polygon in getattr(shape, "geoms", [shape]):
            if polygon.is_empty:
                continue
            rings = [
                [(width + (u - middle[0]) * scale * 2, size - (v - middle[1]) * scale * 2) for u, v in ring.coords]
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
    return big.resize((width, size), Image.LANCZOS), place


def _caption(pen, x: float, y: float, text: str) -> None:
    pen.text((x + 8, y + 6), _plain(text), font=_font(11), fill="#666666", stroke_width=3, stroke_fill="#f7f8fa")


def _overlap(a: tuple, b: tuple) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def _draw_marks(tile, marks: list[Mark], place) -> None:
    from PIL import ImageDraw

    pen, font = ImageDraw.Draw(tile), _font(14)
    pixels = np.asarray(tile).astype(int)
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
        # Covering another label is worst, drifting away from its line is bad, covering the drawing is a pity.
        empty = np.abs(pixels - pixels[1, 1]).sum(axis=2) < 12

        def cost(candidate) -> float:
            x0, y0, x1, y1 = (int(v) for v in candidate)
            away = max(left - x1, x0 - right, 0) + max(top - y1, y0 - bottom, 0)
            crossed = 4 * sum(_overlap(candidate, other) for other in taken)
            return crossed + 40 * max(away - 12, 0) + 0.5 * float((~empty[y0:y1, x0:x1]).sum())

        box = min(boxes, key=cost)
        taken.append(box)
        pen.text(box[:2], text, font=font, fill=color, stroke_width=3, stroke_fill="white")


def _size_text(mesh) -> str:
    return " × ".join(f"{v:.0f}" for v in mesh.extents) + " mm"


def _rating_text(rating: dict[str, Any]) -> str:
    return describe(rating) + (": " + rating["reasons"][0] if rating["reasons"] else "")


def _output(folder: str | Path) -> Path:
    from .paths import prepare_output_dir

    return prepare_output_dir(Path(folder))


def draw_ideas(
    folder: str | Path,
    ideas: list[Idea],
    *,
    title: str = "Ideas",
    front: str = "-y",
    view: str = "above",
    part_view: str | None = None,
    color: str | None = None,
    colors: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Write ideas.jpg: every idea alone, in use when it has surroundings, and cut open when it has a cut.

    Each idea also gets a rough rating of how hard it is to print, with plastic and time.

    view "below" looks up from underneath, for parts under a desk, shelf or
    ceiling; "top" and "straight" look at flat things such as signs and cutters.
    part_view is a different view for the row that shows the part alone.
    color is the colour the user wants to print in, such as "white" or "#2f6b4f";
    colors sets single things or pieces by name, such as {"plant": "green", "lid": "black"}.
    """
    from PIL import Image, ImageDraw

    if not 2 <= len(ideas) <= MAX_IDEAS:
        raise ValueError(f"Compare 2 to {MAX_IDEAS} ideas, got {len(ideas)}; for a single solution use draw_draft")
    direction = _main_direction(front, view)
    alone_direction = _main_direction(front, part_view or view)
    colors = _colors(
        [n for i in ideas for n in _named(i.part)],
        [n for i in ideas for n in i.bought],
        [n for i in ideas for n in i.around],
        color,
        colors,
    )
    pieces = [_pieces(i.part, colors) for i in ideas]
    bought = [[(n, _drawable(s, n), colors[n]) for n, s in i.bought.items()] for i in ideas]
    around = [[(n, _drawable(s, n), colors[n]) for n, s in i.around.items()] for i in ideas]
    parts = [_whole(p) for p in pieces]
    alone = [_scene([*p, *b]) for p, b in zip(pieces, bought)]
    used = [_scene([*p, *b, *a]) if a else None for p, b, a in zip(pieces, bought, around)]
    size = 300 if len(ideas) == 4 else 340
    # One scale per row, so the ideas can be compared by eye. Much smaller ones are enlarged and say so.
    spans = [_span(m, alone_direction) for m, _ in alone]
    enlarged = [max(spans) / span > 2.0 for span in spans]
    alone_scales = [(size - 30) / max(spans) * (min(max(spans) / span, 3.0) if big else 1.0) for span, big in zip(spans, enlarged)]
    used_scale = (size - 24) / max((_span(u[0], direction) for u in used if u), default=1.0)
    cut_spans = []
    for part, idea in zip(parts, ideas):
        if idea.cut:
            _, _, right, up = _cut_plane(part, idea.cut, front)
            cut_spans.append(max(np.ptp(part.vertices @ right), np.ptp(part.vertices @ up)))
    cut_scale = size * 0.8 / max(cut_spans, default=1.0)

    width = 2 * _MARGIN + len(ideas) * (size + _GAP) - _GAP
    groups = [_entries(*layers) for layers in zip(pieces, bought, around)]
    rows = _legend([e for group in groups for e in group], width - 2 * _MARGIN)
    ratings = [rate(i.part) for i in ideas]
    notes = [
        [(line, "#333333") for line in textwrap.wrap(_plain(idea.note), size // 7)]
        + [(line, _RATING[r["level"]]) for line in textwrap.wrap(_plain(_rating_text(r)), size // 7)]
        for idea, r in zip(ideas, ratings)
    ]
    top = 64 + 18 * len(rows)
    caption = 46 + 16 * max(len(n) for n in notes)
    height = top + caption + size + (_GAP + size) * (any(used) + bool(cut_spans)) + _MARGIN
    canvas = Image.new("RGB", (width, height), "white")
    pen = ImageDraw.Draw(canvas)
    _draw_head(pen, title, "ROUGH IDEAS — NOT VERIFIED", rows)
    for i, idea in enumerate(ideas):
        x, y = _MARGIN + i * (size + _GAP), top
        # The letter is added here; drop one that is already part of the name.
        letter = chr(65 + i)
        name = re.sub(rf"^{letter}\s*[:.)–-]?\s+(?=\S)", "", idea.name)
        pen.text((x, y), _plain(f"{letter}  {name}"), font=_font(16), fill="#111111")
        # The size is compared with the print bed, so it leaves out what is bought.
        printed = _size_text(parts[i]) + (" printed" if idea.bought else "")
        pen.text((x, y + 22), _plain(printed), font=_font(12), fill="#777777")
        for n, (line, ink) in enumerate(notes[i]):
            pen.text((x, y + 39 + 16 * n), line, font=_font(12), fill=ink)
        y += caption
        canvas.paste(_view(*alone[i], alone_direction, size, alone_scales[i]), (x, y))
        if enlarged[i]:
            _caption(pen, x, y, "enlarged")
        if used[i]:
            y += size + _GAP
            canvas.paste(_view(*used[i], direction, size, used_scale), (x, y))
            _caption(pen, x, y, "in use")
        if idea.cut:
            y = height - _MARGIN - size
            layers = [*around[i], *bought[i], *pieces[i]]
            canvas.paste(_cut_tile(parts[i], layers, idea.cut, front, size, scale=cut_scale)[0], (x, y))
            _caption(pen, x, y, "cut open")
    out = _output(folder) / "ideas.jpg"
    canvas.save(out, quality=90)
    warnings = [
        f"{chr(65 + i)}: {text}"
        for i in range(len(ideas))
        for text in _overlaps(pieces[i], [*bought[i], *around[i]], among_pieces=False)
    ]
    return {"jpg": str(out), "warnings": warnings, "printing": {chr(65 + i): r for i, r in enumerate(ratings)}}


def draw_draft(
    folder: str | Path,
    part: Any,
    *,
    title: str = "Draft",
    around: Mapping[str, Any] | None = None,
    bought: Mapping[str, Any] | None = None,
    cut: tuple[str, float] | None = None,
    marks: list[Mark] | None = None,
    front: str = "-y",
    view: str = "above",
    color: str | None = None,
    colors: Mapping[str, str] | None = None,
    final: bool = False,
    view_3d: bool = True,
) -> dict[str, Any]:
    """Write draft.jpg and draft.html for the draft approval. Runs no checks.

    view, color and colors work as in draw_ideas; view only turns the main picture.
    final draws the finished part for the hand-off instead: final.jpg and final.html.
    """
    from PIL import Image, ImageDraw

    views = _directions(front)
    main = _main_direction(front, view)
    if view == "top":
        # The top replaces the least useful of the four small views.
        views = {**{k: v for k, v in views.items() if k != "straight from the front"}, VIEWS["top"]: main}
    colors = _colors(list(_named(part)), list(bought or {}), list(around or {}), color, colors)
    pieces = _pieces(part, colors)
    mesh = _whole(pieces)
    extra = [(n, _drawable(s), colors[n]) for n, s in (bought or {}).items()]
    things = [(n, _drawable(s), colors[n]) for n, s in (around or {}).items()]
    others = [*extra, *things]
    marks = list(marks or [])
    if any(m.in_use for m in marks) and not others:
        raise ValueError("A mark with in_use=True needs something in around or bought")
    near, wide_marks = [m for m in marks if not m.in_use], [m for m in marks if m.in_use]

    big: list[tuple[str, Any]] = []
    if others:
        scene, shades = _scene([*pieces, *others])
        scene = _room_for(scene, wide_marks)
        scale = (_BIG - 30) / _span(scene, main)
        tile = _view(scene, shades, main, _BIG, scale)
        _draw_marks(tile, wide_marks, _placer(scene, main, _BIG, scale))
        big.append(("in use", tile))
    strip = None
    if cut:
        _, _, right, up = _cut_plane(mesh, cut, front)
        flat = np.ptp(mesh.vertices @ up) / max(np.ptp(mesh.vertices @ right), 1e-6)
        # A wide, low part would be a thin line in a square tile, so it gets the full width.
        long = flat < 0.5
        size = int(np.clip(flat * 1.5 * (_BIG * 2), _SMALL, _BIG)) if long else _BIG
        layers = [*things, *extra, *pieces]
        tile, place = _cut_tile(mesh, layers, cut, front, size, near, width=2 * _BIG + _GAP if long else _BIG)
        _draw_marks(tile, near, place)
        if long:
            strip = ("cut open", tile)
        else:
            big.append(("cut open", tile))

    size = _SMALL if big or strip else _BIG
    shown = mesh if cut else _room_for(mesh, near)
    scale = (size - 30) / max(_span(shown, d) for d in views.values())
    small = [(name, _view(shown, _scene(pieces)[1], d, size, scale)) for name, d in views.items()]
    if near and not cut:
        _draw_marks(dict(small)[VIEWS[view]], near, _placer(shown, main, size, scale))

    step, wide = _SMALL + _GAP, _BIG + _GAP
    if len(big) == 2:
        spots = [(0, 0), (wide, 0), *((i * step, wide) for i in range(4))]
        height = wide + _SMALL
    elif big:
        spots = [(0, 0), *((wide + (i % 2) * step, (i // 2) * step) for i in range(4))]
        height = _BIG
    elif strip:
        spots = [(i * step, 0) for i in range(4)]
        height = _SMALL
    else:
        spots = [((i % 2) * wide, (i // 2) * wide) for i in range(4)]
        height = wide + _BIG

    if strip:
        spots = [*spots, (0, height + _GAP)]
        height += _GAP + strip[1].height
    width = 2 * _MARGIN + wide + _BIG
    entries = _entries(pieces, extra, things)
    rows = _legend(entries, width - 2 * _MARGIN) if len(entries) > 1 else []
    top = 62 + (2 + 18 * len(rows) if rows else 0)
    canvas = Image.new("RGB", (width, top + height + _MARGIN), "white")
    pen = ImageDraw.Draw(canvas)
    notice = "FINISHED SHAPE" if final else NOTICE
    line = [notice, _size_text(mesh)] + (["red = assumed size" if final else "red = guess, please check"] if any(m.guess for m in marks) else [])
    rating = rate(part)
    if not final:
        line.append(describe(rating))
    _draw_head(pen, title, " · ".join(line), rows)
    for (x, y), (name, tile) in zip(spots, [*big, *small, *([strip] if strip else [])]):
        canvas.paste(tile, (_MARGIN + x, top + y))
        _caption(pen, _MARGIN + x, top + y, name)

    out = _output(folder)
    stem = "final" if final else "draft"
    jpg, page = out / f"{stem}.jpg", out / f"{stem}.html"
    canvas.save(jpg, quality=90)
    page.unlink(missing_ok=True)
    if view_3d:
        names = [text for _, text in entries]
        items = [(name, m, c) for name, (_, m, c) in zip(names, [*pieces, *others])]
        written = _write_3d(page, title, items, main, cut, mesh, notice)
    return {
        "jpg": str(jpg),
        "html": str(page) if view_3d and written else None,
        "warnings": _overlaps(pieces, others),
        "printing": rating,
    }


def _write_3d(page: Path, title: str, items: list[Layer], direction: np.ndarray, cut, part, notice: str) -> bool:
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
        template.replace("__TITLE__", html.escape(title)).replace("__NOTICE__", notice).replace("__SCENE__", payload),
        encoding="utf-8",
    )
    return True
