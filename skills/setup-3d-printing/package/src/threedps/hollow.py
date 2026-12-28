"""Find thick interiors where a cavity would use less plastic than infill does."""

from __future__ import annotations

from typing import Any

import numpy as np

_CELLS = 90
_MIN_PITCH_MM = 0.5
_MIN_SAVING_G = 0.5
_MIN_SAVING_FRACTION = 0.05


def suggest_hollow(
    mesh,
    *,
    wall_mm: float,
    infill_pct: float,
    density_g_cm3: float,
    part_g: float,
) -> dict[str, Any] | None:
    """Regions worth hollowing, or None.

    A solid model is already printed as walls plus sparse infill, so a cavity
    only removes infill while adding walls around itself. The saving is that net
    difference, rounded down by the voxel grid. Strength is not evaluated.
    """
    from scipy import ndimage

    infill = infill_pct / 100.0
    minimum_g = max(_MIN_SAVING_G, part_g * _MIN_SAVING_FRACTION)
    if not mesh.is_volume or mesh.volume * infill * density_g_cm3 / 1000.0 < minimum_g:
        return None
    if any(body.volume < 0 for body in mesh.split(only_watertight=False)):
        return None  # already has a sealed cavity, which voxel filling would close

    pitch = max(float(mesh.extents.max()) / _CELLS, _MIN_PITCH_MM)
    grid = mesh.voxelized(pitch).fill("holes")
    solid = np.pad(grid.matrix, 1)
    depth = ndimage.distance_transform_edt(solid) * pitch
    # One extra cell keeps the remaining wall at least wall_mm despite the grid.
    core = depth > wall_mm + pitch
    labels, count = ndimage.label(core)

    regions = []
    for index, box in enumerate(ndimage.find_objects(labels), 1):
        cells = np.pad(labels[box] == index, 1)
        volume = float(cells.sum()) * pitch**3
        area = sum(int(np.count_nonzero(np.diff(cells.astype(np.int8), axis=a))) for a in range(3)) * pitch**2
        saves_g = (volume * infill - area * wall_mm * (1.0 - infill)) * density_g_cm3 / 1000.0
        if saves_g <= 0:
            continue
        low = np.array([s.start for s in box]) - 1
        high = np.array([s.stop for s in box]) - 2
        corners = [grid.indices_to_points(i[None, :].astype(float))[0] for i in (low, high)]
        regions.append(
            {
                "from_mm": [round(float(v), 1) for v in corners[0] - pitch / 2],
                "to_mm": [round(float(v), 1) for v in corners[1] + pitch / 2],
                "volume_mm3": round(volume, 1),
                "saves_g": round(saves_g, 2),
            }
        )
    regions.sort(key=lambda r: -r["saves_g"])
    total = round(sum(r["saves_g"] for r in regions), 2)
    if total < minimum_g:
        return None
    return {"wall_mm": round(wall_mm, 2), "saves_g": total, "regions": regions[:5]}
