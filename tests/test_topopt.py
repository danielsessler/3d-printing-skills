"""Input files for the optional topology optimizer."""

from __future__ import annotations

import pytest
import trimesh
import yaml

from threedps.helpers import at, box, cylinder
from threedps.topopt import export_topopt, weight_n


def bracket(**changes):
    from build123d import Rot

    screw = at(Rot(0, 90, 0) * cylinder(9, 60), -1, 15, 50)
    options = {
        "fixed": {"wall_plate": box(4, 30, 60)},
        "loads": {"seat": at(box(12, 30, 4), 48, 0, 56)},
        "cases": {"hang": {"seat": weight_n(2)}, "push": {"seat": [0, 20, 0]}},
        "keep_out": {"screw_hole": screw},
        "material": "petg",
        "voxel_mm": 3,
        **changes,
    }
    return box(60, 30, 60), options


def test_problem_file(tmp_path):
    design, options = bracket()
    result = export_topopt(tmp_path / "opt", design, **options)
    assert "wall_plate is only 4 mm thick" in " ".join(result["warnings"])
    data = yaml.safe_load(open(result["problem"]))
    assert data["regions"]["load"] == {"seat": "seat.stl"}
    assert data["regions"]["keep_out"] == ["screw_hole.stl"]
    assert data["load_cases"][0]["forces"][0]["force"] == [0.0, 0.0, -58.86]
    assert data["material"]["density"] == 1.27
    for name in ("design", "wall_plate", "seat", "screw_hole"):
        assert trimesh.load(tmp_path / "opt" / f"{name}.stl").is_volume


def test_voxel_size_follows_the_part(tmp_path):
    design, options = bracket(voxel_mm=None)
    assert 25_000 < export_topopt(tmp_path, design, **options)["voxels"] <= 40_000


@pytest.mark.parametrize(
    "changes",
    [
        {"material": "tpu"},
        {"fraction": 1.0},
        {"voxel_mm": 0.5},
        {"iterations": 20},
        {"fixed": {}},
        {"cases": {"hang": {"hook": [0, 0, -1]}}},
        {"cases": {"hang": {"seat": [0, 0, 0]}}},
        {"cases": {"hang: x": {"seat": [0, 0, -1]}}},
        {"loads": {"seat": at(box(5, 5, 5), 100, 0, 0)}},
        {"keep_out": {"Seat": box(1, 1, 1)}},
        {"keep_out": {"hole": at(box(20, 40, 20), 45, -5, 50)}},
    ],
)
def test_impossible_problems_are_rejected(tmp_path, changes):
    design, options = bracket(**changes)
    with pytest.raises(ValueError):
        export_topopt(tmp_path / "opt", design, **options)
    assert not (tmp_path / "opt").exists()


def test_weight():
    assert weight_n(1, safety=1) == [0.0, 0.0, -9.81]
    with pytest.raises(ValueError):
        weight_n(0)
