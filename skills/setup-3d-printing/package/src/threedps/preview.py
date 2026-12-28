"""Lightweight headless SVG previews (no GPU, no heavy render deps).

Pictures confirm the numbers; they never replace them.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

VIEWS = {
    "iso": (np.array([1.0, -1.2, 0.9]), np.array([0.0, 0.0, 1.0])),
    "front": (np.array([0.0, -1.0, 0.0]), np.array([0.0, 0.0, 1.0])),
    "top": (np.array([0.0, 0.0, 1.0]), np.array([0.0, 1.0, 0.0])),
    "right": (np.array([1.0, 0.0, 0.0]), np.array([0.0, 0.0, 1.0])),
}

PANEL = 300
PAD = 26
TITLE_H = 22
MAX_FACES = 4000


def _basis(view_dir: np.ndarray, up_hint: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (right, up, forward_towards_viewer) orthonormal basis."""
    d = view_dir / np.linalg.norm(view_dir)
    right = np.cross(up_hint, d)
    if np.linalg.norm(right) < 1e-6:
        right = np.array([1.0, 0.0, 0.0])
    right = right / np.linalg.norm(right)
    up = np.cross(d, right)
    up = up / np.linalg.norm(up)
    return right, up, d


def _overhang_mask(mesh, limit_deg: float) -> np.ndarray:
    normals = mesh.face_normals
    centroids = mesh.triangles_center
    zmin = float(mesh.vertices[:, 2].min())
    nz = np.clip(normals[:, 2], -1.0, 1.0)
    angles = np.degrees(np.arcsin(np.clip(-nz, 0.0, 1.0)))
    bed = (np.abs(centroids[:, 2] - zmin) < 0.08) & (normals[:, 2] < -0.5)
    return (normals[:, 2] < -1e-4) & (~bed) & (angles > limit_deg)


def render_preview_svg(
    mesh,
    out_path: str | Path,
    *,
    title: str = "3D print preview",
    overhang_limit_deg: float = 45.0,
    markers: list[dict[str, Any]] | None = None,
) -> Path:
    """Write a 4-view orthographic SVG with overhang faces highlighted."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    verts = np.asarray(mesh.vertices, dtype=float)
    faces = np.asarray(mesh.faces, dtype=int)
    normals = np.asarray(mesh.face_normals, dtype=float)
    areas = np.asarray(mesh.area_faces, dtype=float)
    over = _overhang_mask(mesh, overhang_limit_deg)

    # If huge, keep the largest faces plus an even stride for shape context.
    if len(faces) > MAX_FACES:
        order_area = np.argsort(-areas)[: MAX_FACES // 2]
        stride = np.linspace(0, len(faces) - 1, MAX_FACES // 2).astype(int)
        keep = np.unique(np.concatenate([order_area, stride]))
        draw_faces = faces[keep]
        draw_normals = normals[keep]
        draw_areas = areas[keep]
        draw_over = over[keep]
        sampled = True
    else:
        draw_faces = faces
        draw_normals = normals
        draw_areas = areas
        draw_over = over
        sampled = False

    light = np.array([0.35, -0.5, 0.8])
    light = light / np.linalg.norm(light)
    markers = markers or []

    n = len(VIEWS)
    gap = 16
    width = PAD * 2 + n * PANEL + (n - 1) * gap
    height = PAD * 2 + PANEL + TITLE_H + 30
    parts: list[str] = []
    parts.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" font-family="system-ui, -apple-system, sans-serif">'
    )
    parts.append(f'<rect width="{width}" height="{height}" fill="#ffffff"/>')
    parts.append(f'<text x="{PAD}" y="20" font-size="14" font-weight="600" fill="#111">{_esc(title)}</text>')
    parts.append(
        f'<text x="{PAD}" y="36" font-size="10" fill="#555">red = overhang &gt; {overhang_limit_deg:g}° (not bed) · numbers decide, pictures confirm</text>'
    )
    base_y = PAD + TITLE_H + 4
    for idx, (vname, (vdir, up_hint)) in enumerate(VIEWS.items()):
        ox = PAD + idx * (PANEL + gap)
        oy = base_y
        right, up, d = _basis(vdir, up_hint)
        # project
        px = verts @ right
        py = verts @ up
        pz = verts @ d  # larger = closer to viewer
        xmin, xmax = float(px.min()), float(px.max())
        ymin, ymax = float(py.min()), float(py.max())
        span = max(xmax - xmin, ymax - ymin, 1e-6)
        scale = (PANEL - 24) / span
        cx = (xmin + xmax) / 2.0
        cy = (ymin + ymax) / 2.0
        parts.append(
            f'<rect x="{ox}" y="{oy}" width="{PANEL}" height="{PANEL}" rx="6" fill="#f7f8fa" stroke="#d5dae1"/>'
        )
        parts.append(
            f'<text x="{ox + 8}" y="{oy + 15}" font-size="11" font-weight="600" fill="#333">{vname}</text>'
        )
        # rotate so view fits; SVG y grows downward -> invert up
        fx = ox + PANEL / 2 + (px - cx) * scale
        fy = oy + PANEL / 2 - (py - cy) * scale
        # face depths and normals in view basis
        tri = draw_faces
        face_depth = pz[tri].mean(axis=1)
        order = np.argsort(face_depth)  # painter: far (small depth) first
        shade = np.clip(0.55 + 0.45 * (draw_normals @ light), 0.15, 1.0)
        parts.append(
            f'<defs><clipPath id="clip{idx}"><rect x="{ox}" y="{oy}" width="{PANEL}" height="{PANEL}" rx="6"/></clipPath></defs>'
        )
        parts.append(f'<g clip-path="url(#clip{idx})">')
        for i in order:
            a, b, c = tri[i]
            if draw_over[i]:
                fill = "#e5484d"
            else:
                g = int(255 * shade[i])
                fill = f"rgb({g},{g},{min(255, g + 6)})"
            pts = f"{fx[a]:.1f},{fy[a]:.1f} {fx[b]:.1f},{fy[b]:.1f} {fx[c]:.1f},{fy[c]:.1f}"
            parts.append(f'<polygon points="{pts}" fill="{fill}" stroke="#2b2f36" stroke-width="0.25"/>')
        # marker dots for findings
        for m in markers:
            try:
                p = np.array([float(m["x"]), float(m["y"]), float(m["z"])])
            except Exception:
                continue
            mx = ox + PANEL / 2 + (float(p @ right) - cx) * scale
            my = oy + PANEL / 2 - (float(p @ up) - cy) * scale
            if ox + 2 <= mx <= ox + PANEL - 2 and oy + 2 <= my <= oy + PANEL - 2:
                parts.append(f'<circle cx="{mx:.1f}" cy="{my:.1f}" r="3.2" fill="#ffb000" stroke="#7a4f00" stroke-width="0.8"/>')
        parts.append("</g>")
        parts.append(
            f'<text x="{ox + 8}" y="{oy + PANEL - 8}" font-size="9" fill="#666">{xmax - xmin:.1f} × {ymax - ymin:.1f} mm view span</text>'
        )
    note = "sampled faces for preview" if sampled else "all faces drawn"
    parts.append(
        f'<text x="{PAD}" y="{height - 10}" font-size="9" fill="#777">3dps lightweight orthographic SVG · {len(faces)} triangles · {note} · orange dots = reported problem spots</text>'
    )
    parts.append("</svg>")
    out.write_text("\n".join(parts))
    return out


def _esc(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
