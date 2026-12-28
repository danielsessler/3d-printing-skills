import pytest
import trimesh

from conftest import write_box_stl

from threedps.brief import normalize_brief
from threedps.hollow import suggest_hollow
from threedps.mesh import load_mesh
from threedps.report import build_improvements
from threedps.rules import estimate_material
from threedps.verify import verify_model

SETTINGS = {"wall_mm": 1.26, "infill_pct": 15.0, "density_g_cm3": 1.24}


def test_big_block_is_worth_hollowing(tmp_path):
    mesh = load_mesh(write_box_stl(tmp_path / "b.stl", 0, 0, 0, 90, 90, 90))
    hollow = suggest_hollow(mesh, part_g=190.0, **SETTINGS)
    region = hollow["regions"][0]
    assert all(low >= 1.26 for low in region["from_mm"])
    assert all(high <= 90 - 1.26 for high in region["to_mm"])

    # Cross-check with the weight estimate of a really hollowed block.
    inner = trimesh.creation.box((85, 85, 85), transform=trimesh.transformations.translation_matrix((45, 45, 45)))
    real = trimesh.boolean.difference([mesh, inner], engine="manifold")

    def grams(m):
        metrics = {"volume_mm3": m.volume, "surface_area_mm2": m.area}
        return estimate_material(metrics, "pla", nozzle_mm=0.4, perimeters=3, infill_pct=15)["part_g"]

    assert hollow["saves_g"] == pytest.approx(grams(mesh) - grams(real), rel=0.25)


def test_no_hollowing_when_extra_walls_cost_more(tmp_path, fixtures):
    slab = load_mesh(write_box_stl(tmp_path / "s.stl", 0, 0, 0, 150, 100, 12))
    assert suggest_hollow(slab, part_g=60.0, **SETTINGS) is None
    for name in ("cube", "missing_face"):
        assert suggest_hollow(load_mesh(fixtures[name]), part_g=4.0, **SETTINGS) is None


def test_already_hollow_parts_are_not_reported(tmp_path):
    outer = trimesh.creation.box((90, 90, 90))
    sealed = trimesh.boolean.difference([outer, trimesh.creation.box((84, 84, 84))], engine="manifold")
    lid_off = trimesh.creation.box((84, 84, 90), transform=trimesh.transformations.translation_matrix((0, 0, 3)))
    tray = trimesh.boolean.difference([outer, lid_off], engine="manifold")
    assert suggest_hollow(sealed, part_g=80.0, **SETTINGS) is None
    assert suggest_hollow(tray, part_g=80.0, **SETTINGS) is None


def test_hollowing_always_asks_and_warns_when_loaded(tmp_path):
    path = write_box_stl(tmp_path / "b.stl", 0, 0, 0, 90, 90, 90)
    brief = normalize_brief({"use_case": "household", "material": "pla", "load": "static"})
    report = verify_model(path, brief, slice_enabled=False)
    item = {i["id"]: i for i in build_improvements(report, "auto")}["HOLLOW"]
    assert item["needs_user"] is True and item["saves_g"] > 0
    assert "load-test" in item["action"]
