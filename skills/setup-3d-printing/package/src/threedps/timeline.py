"""Side-by-side pictures of how a part changed between verify runs.

Keeps the first and the latest few versions of the mesh in history.npz and draws
them at one common scale into changes.jpg and changes.svg.
"""

from __future__ import annotations

import base64
import io
import json
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from .preview import _basis, _esc, _overhang_mask

HISTORY_NAME = "history.npz"
IMAGE_STEM = "changes"

_MAX_STEPS = 5
_MAX_FACES = 40_000
_PANEL = 320
_GAP = 14
_MARGIN = 20
_HEADER = 58
_CAPTION = 50
_SUPERSAMPLE = 2
_CHANGED_MM = 0.05
_VIEWS = (
    ("from above", np.array([1.0, -1.2, 0.9])),
    ("from below", np.array([1.0, -1.2, -0.9])),
    ("opposite side, from above", np.array([-1.0, 1.2, 0.9])),
    ("opposite side, from below", np.array([-1.0, 1.2, -0.9])),
)
_BACKGROUND = (247, 248, 250)
_GREY, _RED, _BLUE = (205, 209, 216), (229, 72, 77), (62, 132, 246)
_PIECES = ((132, 190, 140), (232, 178, 96), (172, 146, 220), (120, 188, 205))
_SYSTEM_FONTS = ("Arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf", "NotoSans-Regular.ttf")
# Pillow's built-in font lacks these characters, and all accented letters.
_FONT_FALLBACK = str.maketrans({"—": "-", "–": "-", "×": "x", "·": "|", "−": "-", "ß": "ss"})
_LEGEND = "blue = surface changed since the previous step · red = steep overhang · all panels at the same scale"


@lru_cache
def _system_font() -> str | None:
    """A font file with accented letters, or None when only Pillow's built-in one is there."""
    from PIL import ImageFont

    for name in _SYSTEM_FONTS:
        try:
            ImageFont.truetype(name, 12)
        except OSError:
            continue
        return name
    return None


@lru_cache
def _font(size: int):
    from PIL import ImageFont

    name = _system_font()
    return ImageFont.truetype(name, size) if name else ImageFont.load_default(size)


def _plain(text: str) -> str:
    """Text with only the characters the picture font can draw."""
    if _system_font():
        return text
    text = unicodedata.normalize("NFKD", text.translate(_FONT_FALLBACK))
    return "".join(c for c in text if not unicodedata.combining(c))


def _lighter(mesh, max_faces: int, tolerances: tuple[float, ...] = (0.02, 0.1, 0.3, 0.6)):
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
    for tolerance in tolerances:
        raw = solid.simplify(tolerance).to_mesh()
        best = trimesh.Trimesh(np.asarray(raw.vert_properties)[:, :3], np.asarray(raw.tri_verts))
        best.metadata["tolerance_mm"] = tolerance
        if len(best.faces) <= max_faces:
            break
    return best


def _simplified(mesh):
    """Lighter copy for drawing, or None when the part is too detailed."""
    mesh = _lighter(mesh, _MAX_FACES)
    return mesh if len(mesh.faces) <= _MAX_FACES else None


def _load(path: Path) -> list[dict[str, Any]]:
    import trimesh

    try:
        with np.load(path, allow_pickle=False) as data:
            return [
                {
                    **meta,
                    "mesh": trimesh.Trimesh(data[f"v{i}"], data[f"f{i}"], process=False),
                    "changed": data[f"c{i}"],
                }
                for i, meta in enumerate(json.loads(str(data["meta"])))
            ]
    except (OSError, ValueError, KeyError):
        return []


def _save(path: Path, steps: list[dict[str, Any]]) -> None:
    arrays: dict[str, Any] = {
        "meta": np.array(json.dumps([{k: v for k, v in s.items() if k not in {"mesh", "changed"}} for s in steps]))
    }
    for i, step in enumerate(steps):
        arrays[f"v{i}"] = np.asarray(step["mesh"].vertices, dtype=np.float32)
        arrays[f"f{i}"] = np.asarray(step["mesh"].faces, dtype=np.int32)
        arrays[f"c{i}"] = step["changed"]
    np.savez_compressed(path, **arrays)


def _alignment(mesh, before) -> np.ndarray:
    """Shift that best lines this version up with the earlier one.

    Export moves every part to the origin, so a feature added on one side would
    otherwise make all untouched surfaces look changed.
    """
    from itertools import product

    from scipy.spatial import cKDTree

    tree = cKDTree(before.vertices)
    options = [
        sorted({0.0, *(round(float(v), 4) for v in (*(before.bounds - mesh.bounds)[:, axis], before.bounds[:, axis].mean() - mesh.bounds[:, axis].mean()))}, key=abs)
        for axis in range(3)
    ]
    best, best_matches = np.zeros(3), -1
    for shift in sorted(product(*options), key=lambda s: sum(map(abs, s))):
        distance, _ = tree.query(mesh.vertices + shift)
        matches = int((distance < _CHANGED_MM).sum())
        if matches > best_matches:
            best, best_matches = np.array(shift), matches
    return best


def _changed_faces(mesh, before) -> np.ndarray:
    """Faces whose centre does not lie on the earlier version's surface."""
    import trimesh

    _, distance, _ = trimesh.proximity.closest_point(before, mesh.triangles_center + _alignment(mesh, before))
    # A coarser copy moves the surface a little everywhere, which is not a change.
    return distance > max(_CHANGED_MM, 2.5 * mesh.metadata.get("tolerance_mm", 0.0))


def _record(steps: list[dict[str, Any]], mesh, snapshot: dict[str, Any], limit_deg: float) -> list[dict[str, Any]]:
    entry = {
        "step": 1,
        "verdict": snapshot["verdict"],
        "estimated_g": snapshot["estimated_g"],
        "sliced_g": snapshot["sliced_g"],
        "limit_deg": limit_deg,
        "mesh": mesh,
        "changed": np.zeros(len(mesh.faces), dtype=bool),
    }
    if not steps:
        return [entry]
    last = steps[-1]
    same_shape = (
        last["mesh"].vertices.shape == mesh.vertices.shape
        and np.array_equal(last["mesh"].faces, mesh.faces)
        and np.allclose(last["mesh"].vertices, mesh.vertices, atol=1e-3)
    )
    if same_shape and last["estimated_g"] == entry["estimated_g"]:
        # Same version checked again: refresh its numbers, keep its picture.
        entry.update(step=last["step"], changed=last["changed"])
        return [*steps[:-1], entry]
    entry["step"] = last["step"] + 1
    if not same_shape:
        entry["changed"] = _changed_faces(mesh, last["mesh"])
    steps = [*steps, entry]
    return steps if len(steps) <= _MAX_STEPS else [steps[0], *steps[-(_MAX_STEPS - 1):]]


def _extent(mesh) -> float:
    """Largest on-screen span over both views, in mm."""
    spans = []
    for _, direction in _VIEWS:
        right, up, _ = _basis(direction, np.array([0.0, 0.0, 1.0]))
        spans += [np.ptp(mesh.vertices @ right), np.ptp(mesh.vertices @ up)]
    return float(max(spans))


def _draw(mesh, colors: np.ndarray, direction: np.ndarray, scale: float, *, size: int = _PANEL, center=None, up_hint=None) -> np.ndarray:
    """Depth-buffered orthographic render as an RGB array, centred on the mesh or on a point of the picture plane."""
    final, size = size, size * _SUPERSAMPLE
    scale *= _SUPERSAMPLE
    right, up, towards = _basis(direction, np.array([0.0, 0.0, 1.0]) if up_hint is None else up_hint)
    vertices = np.asarray(mesh.vertices, dtype=float)
    x, y, depth = vertices @ right, vertices @ up, vertices @ towards
    cx, cy = ((x.min() + x.max()) / 2, (y.min() + y.max()) / 2) if center is None else center
    x = (x - cx) * scale + size / 2
    y = size / 2 - (y - cy) * scale
    image = np.full((size, size, 3), _BACKGROUND, dtype=np.uint8)
    buffer = np.full((size, size), -np.inf)

    light = right * 0.35 + up * 0.55 + towards * 0.75
    light /= np.linalg.norm(light)
    normals = np.asarray(mesh.face_normals)
    shade = np.clip(0.72 + 0.28 * (normals @ light), 0.55, 1.0)
    shaded = (colors * shade[:, None]).astype(np.uint8)
    for i, (a, b, c) in enumerate(np.asarray(mesh.faces)):
        x0, x1 = max(int(min(x[a], x[b], x[c])), 0), min(int(max(x[a], x[b], x[c])) + 1, size - 1)
        y0, y1 = max(int(min(y[a], y[b], y[c])), 0), min(int(max(y[a], y[b], y[c])) + 1, size - 1)
        area = (x[b] - x[a]) * (y[c] - y[a]) - (x[c] - x[a]) * (y[b] - y[a])
        if x1 < x0 or y1 < y0 or abs(area) < 1e-9:
            continue
        px, py = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        wb = ((px - x[a]) * (y[c] - y[a]) - (x[c] - x[a]) * (py - y[a])) / area
        wc = ((x[b] - x[a]) * (py - y[a]) - (px - x[a]) * (y[b] - y[a])) / area
        wa = 1.0 - wb - wc
        z = wa * depth[a] + wb * depth[b] + wc * depth[c]
        window = (slice(y0, y1 + 1), slice(x0, x1 + 1))
        visible = (wa >= -1e-6) & (wb >= -1e-6) & (wc >= -1e-6) & (z > buffer[window])
        buffer[window][visible] = z[visible]
        image[window][visible] = shaded[i]

    # Outline sharp and open edges so shapes stay readable in flat shading.
    sharp = mesh.face_adjacency_edges[mesh.face_adjacency_angles > np.radians(25)]
    unique, counts = np.unique(mesh.edges_sorted, axis=0, return_counts=True)
    # Just enough to win against the faces an edge belongs to; more would show edges behind thin walls.
    bias = 0.5 / scale
    lines = np.zeros((size, size), dtype=bool)
    for a, b in np.vstack([sharp, unique[counts == 1]]):
        n = int(max(abs(x[a] - x[b]), abs(y[a] - y[b]))) + 2
        t = np.linspace(0.0, 1.0, n)
        ex = np.clip((x[a] + (x[b] - x[a]) * t).astype(int), 0, size - 2)
        ey = np.clip((y[a] + (y[b] - y[a]) * t).astype(int), 0, size - 2)
        ez = depth[a] + (depth[b] - depth[a]) * t + bias
        for dx, dy in ((0, 0), (1, 0), (0, 1)):
            seen = ez >= buffer[ey + dy, ex + dx]
            lines[ey[seen] + dy, ex[seen] + dx] = True
    # Fine patterns have so many edges that full outlines would hide the shape.
    share = lines.sum() / max(np.isfinite(buffer).sum(), 1)
    strength = float(np.clip(0.12 / max(share, 1e-6), 0.25, 1.0))
    below = image[lines]
    ink = np.where(below.mean(axis=1, keepdims=True) < 100, 165, np.array((52, 58, 68)))
    image[lines] = (below * (1 - strength) + ink * strength).astype(np.uint8)
    return image.reshape(final, _SUPERSAMPLE, final, _SUPERSAMPLE, 3).mean(axis=(1, 3)).astype(np.uint8)


def _step_panels(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    basis = "sliced_g" if all(s["sliced_g"] is not None for s in steps) else "estimated_g"
    label = "sliced" if basis == "sliced_g" else "estimated"
    panels = []
    for i, step in enumerate(steps):
        mesh = step["mesh"]
        colors = np.tile(np.array(_GREY, dtype=float), (len(mesh.faces), 1))
        colors[step["changed"]] = _BLUE
        colors[_overhang_mask(mesh, step["limit_deg"] + 0.5)] = _RED
        grams = step[basis]
        text = f"{grams:g} g {label}" if grams is not None else "weight unknown (open mesh)"
        before = steps[i - 1][basis] if i else None
        if grams is not None and before is not None and round(grams - before, 2):
            text += f" ({grams - before:+.2f} g)"
        title = f"Step {step['step']}" + (" (now)" if i == len(steps) - 1 else "")
        panels.append({"mesh": mesh, "colors": colors, "title": f"{title}: {step['verdict']}", "text": text})
    return panels


def _split_panel(pieces: list[Any]) -> dict[str, Any]:
    """Suggested pieces next to each other, each in its print orientation."""
    import trimesh

    placed, colors, offset = [], [], 0.0
    for i, piece in enumerate(pieces):
        piece = piece.copy()
        piece.apply_translation([offset - piece.bounds[0][0], -piece.bounds[0][1], -piece.bounds[0][2]])
        offset = piece.bounds[1][0] + 0.15 * float(piece.extents.max())
        placed.append(piece)
        colors.append(np.tile(np.array(_PIECES[i % len(_PIECES)], dtype=float), (len(piece.faces), 1)))
    return {
        "mesh": trimesh.util.concatenate(placed),
        "colors": np.vstack(colors),
        "title": f"Suggestion: split into {len(pieces)} pieces",
        "text": "shown as printed; screw or glue afterwards",
    }


def _write_images(out_dir: Path, name: str, panels: list[dict[str, Any]]) -> dict[str, str]:
    from PIL import Image, ImageDraw

    scale = (_PANEL - 36) / max(max(_extent(p["mesh"]) for p in panels), 1e-6)
    # A single version has nothing beside it, so its views share the width.
    across = 2 if len(panels) == 1 else 1
    columns, rows = len(panels) * across, len(_VIEWS) // across
    width = max(2 * _MARGIN + columns * _PANEL + (columns - 1) * _GAP, 700)
    height = _HEADER + _CAPTION + rows * _PANEL + (rows - 1) * _GAP + _MARGIN
    canvas = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(canvas)
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" font-family="system-ui, sans-serif">',
        f'<rect width="{width}" height="{height}" fill="#fff"/>',
    ]

    def text(x: int, y: int, value: str, size: int, color: str) -> None:
        draw.text((x, y), _plain(value), font=_font(size), fill=color)
        svg.append(f'<text x="{x}" y="{y + size}" font-size="{size}" fill="{color}">{_esc(value)}</text>')

    text(_MARGIN, 10, name, 18, "#111111")
    text(_MARGIN, 36, _LEGEND, 12, "#555555")
    for column, panel in enumerate(panels):
        x = _MARGIN + column * (_PANEL + _GAP)
        text(x, _HEADER + 8, panel["title"], 14, "#111111")
        text(x, _HEADER + 27, panel["text"], 13, "#444444")
        for index, (view, direction) in enumerate(_VIEWS):
            left = x + index % across * (_PANEL + _GAP)
            y = _HEADER + _CAPTION + index // across * (_PANEL + _GAP)
            tile = Image.fromarray(_draw(panel["mesh"], panel["colors"], direction, scale))
            canvas.paste(tile, (left, y))
            encoded = io.BytesIO()
            tile.save(encoded, "PNG", optimize=True)
            data = base64.b64encode(encoded.getvalue()).decode()
            svg.append(f'<image x="{left}" y="{y}" width="{_PANEL}" height="{_PANEL}" href="data:image/png;base64,{data}"/>')
            text(left + 8, y + 6, view, 11, "#777777")
    svg.append("</svg>")
    jpg_path, svg_path = out_dir / f"{IMAGE_STEM}.jpg", out_dir / f"{IMAGE_STEM}.svg"
    canvas.save(jpg_path, quality=90)
    svg_path.write_text("\n".join(svg), encoding="utf-8")
    return {"jpg": str(jpg_path), "svg": str(svg_path)}


def update_timeline(
    out_dir: Path,
    mesh,
    snapshot: dict[str, Any],
    *,
    name: str,
    overhang_limit_deg: float,
    continues: bool,
    split_pieces: list[Any] | None = None,
) -> dict[str, str] | None:
    """Add this run to the history and redraw the pictures. None if too detailed to draw."""
    light = _simplified(mesh)
    if light is None:
        for stale in (HISTORY_NAME, f"{IMAGE_STEM}.jpg", f"{IMAGE_STEM}.svg"):
            (out_dir / stale).unlink(missing_ok=True)
        return None
    steps = _record(_load(out_dir / HISTORY_NAME) if continues else [], light, snapshot, overhang_limit_deg)
    _save(out_dir / HISTORY_NAME, steps)
    panels = _step_panels(steps)
    if split_pieces:
        pieces = [_simplified(p) for p in split_pieces]
        if all(p is not None for p in pieces):
            panels.append(_split_panel(pieces))
    return _write_images(out_dir, name, panels)
