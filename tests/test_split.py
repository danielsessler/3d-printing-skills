import pytest
import trimesh

from conftest import write_box_stl

from threedps.brief import normalize_brief
from threedps.mesh import load_mesh
from threedps.report import build_improvements, render_summary
from threedps.split import suggest_split
from threedps.verify import verify_model

BED = [220.0, 220.0, 250.0]


@pytest.fixture
def spool(tmp_path):
    """Two wide flanges on a thin core: no single orientation avoids supports."""
    def disc(radius, height, z):
        return trimesh.creation.cylinder(
            radius=radius, height=height, sections=64,
            transform=trimesh.transformations.translation_matrix((0, 0, z + height / 2)),
        )

    mesh = trimesh.boolean.union([disc(25, 4, 0), disc(8, 30, 2), disc(25, 4, 30)], engine="manifold")
    path = tmp_path / "spool.stl"
    mesh.export(str(path))
    return path


@pytest.fixture
def flared(tmp_path):
    """Core flaring out at both ends too shallowly to print without supports."""
    profile = [(0, 0), (25, 0), (25, 2), (8, 7), (8, 30), (25, 35), (25, 37), (0, 37)]
    path = tmp_path / "flared.stl"
    trimesh.creation.revolve(profile, sections=64).export(str(path))
    return path


def test_split_removes_supports_from_spool(spool):
    split = suggest_split(load_mesh(spool), overhang_limit_deg=45, bed_mm=BED)
    assert len(split["pieces"]) == 2
    assert split["problem_area_now_mm2"] > 1000
    assert split["problem_area_split_mm2"] < 1
    # Lengthwise through the middle: as clean as cutting off a flange, with a bigger joint.
    assert split["position_mm"] == 0.0 and split["joint_area_mm2"] == pytest.approx(816, rel=0.02)


def test_no_split_when_not_needed(fixtures):
    for name in ("cube", "overhang_t", "missing_face"):  # the T prints support-free upside down
        assert suggest_split(load_mesh(fixtures[name]), overhang_limit_deg=45, bed_mm=BED) is None


def test_split_oversized_part_to_fit_bed(tmp_path):
    path = write_box_stl(tmp_path / "long.stl", 0, 0, 0, 380, 50, 20)
    split = suggest_split(load_mesh(path), overhang_limit_deg=45, bed_mm=BED)
    assert split["needed_to_fit_bed"] is True
    assert (split["axis"], split["position_mm"]) == ("x", 190.0)


def test_split_always_asks_and_warns_when_loaded(flared):
    brief = normalize_brief({"use_case": "household", "material": "pla", "load": "static"})
    report = verify_model(flared, brief, slice_enabled=False)
    item = {i["id"]: i for i in build_improvements(report, "auto")}["SPLIT"]
    assert item["needs_user"] is True and item["saves_g"] > 0
    assert "load-test" in item["action"]
    assert "screw or glue" in render_summary(report)
