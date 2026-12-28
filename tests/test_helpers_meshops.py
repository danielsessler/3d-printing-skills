import math

import pytest

from threedps.helpers import (
    at,
    bounding_box_mm,
    box,
    bracket_plate,
    check_export,
    clearance_hole,
    cylinder,
    export_part,
    hole,
    l_bracket,
    seat,
    teardrop_hole,
    tray,
    tray_lid,
    tube,
)
from threedps.mesh import analyze_mesh, load_mesh
from threedps.mesh_ops import boolean_mesh, transform_mesh


def test_box_hole_and_clearance_hole():
    b = box(40, 25, 12)
    assert bounding_box_mm(b)["size"] == [40.0, 25.0, 12.0]
    h = hole(b, 4.0, 20, 12.5)
    assert h.is_valid
    expected = 40 * 25 * 12 - math.pi * 4 * 12
    assert h.volume == pytest.approx(expected, rel=1e-3)
    ch = clearance_hole(b, 3.0, 10, 10, clearance_mm=0.2)
    expected_ch = 40 * 25 * 12 - math.pi * (1.7**2) * 12
    assert ch.volume == pytest.approx(expected_ch, rel=1e-3)


def test_tube_and_cylinder():
    c = cylinder(10, 20)
    assert c.volume == pytest.approx(math.pi * 25 * 20, rel=1e-3)
    t = tube(10, 6, 20)
    assert t.volume == pytest.approx(math.pi * (25 - 9) * 20, rel=1e-2)


def test_tray_and_lid_fit_dimensions():
    t = tray(40, 30, 15, wall=2.0, floor=1.5)
    size = bounding_box_mm(t)["size"]
    assert size == pytest.approx([44.0, 34.0, 16.5], abs=0.05)
    lid = tray_lid(40, 30, wall=2.0, tray_wall=2.0, clearance=0.25, lip_height=3.0, thickness=2.0)
    lid_size = bounding_box_mm(lid)["size"]
    # cavity = tray outer + 2*clearance = 44.5 x 34.5; total adds 2*wall = 48.5 x 38.5
    assert lid_size[0] == pytest.approx(48.5, abs=0.05)
    assert lid_size[1] == pytest.approx(38.5, abs=0.05)
    assert lid_size[2] == pytest.approx(2.0 + 3.0 - 0.2, abs=0.05)
    assert lid.is_valid


def test_bracket_plate_and_l_bracket():
    p = bracket_plate(30, 20, 3.0)
    assert bounding_box_mm(p)["size"] == pytest.approx([30, 20, 3], abs=0.01)
    assert p.is_valid
    lb = l_bracket(40, 30, 20, 3.0)
    assert bounding_box_mm(lb)["size"][0] == pytest.approx(40, abs=0.1)
    assert bounding_box_mm(lb)["size"][2] == pytest.approx(30, abs=0.1)
    assert lb.is_valid


def test_teardrop_hole_removes_material():
    body = box(12, 20, 20)
    t = teardrop_hole(body, 6.0, 6, 10, z=10, axis="y")
    assert t.is_valid
    assert t.volume < body.volume - 400  # ~600 mm3 removed
    assert bounding_box_mm(t)["size"] == pytest.approx([12, 20, 20], abs=0.01)


def test_teardrop_axis_x():
    body = box(20, 12, 20)
    t = teardrop_hole(body, 6.0, 10, 6, z=10, axis="x")
    assert t.is_valid
    assert t.volume < body.volume - 400


def test_seat_and_at():
    b = at(box(10, 10, 10), 5, 0, 0)
    assert bounding_box_mm(seat(b))["min"] == [0.0, 0.0, 0.0]


def test_export_part_and_check(tmp_path):
    part = hole(box(30, 20, 10), 3.4, 15, 10)
    out = export_part(part, tmp_path / "part.stl")
    assert out.exists()
    info = check_export(out)
    assert info["watertight"] is True
    assert info["extents_mm"] == [30.0, 20.0, 10.0]
    step = export_part(part, tmp_path / "part.step", do_seat=False)
    assert step.exists() and step.stat().st_size > 100
    with pytest.raises(ValueError):
        export_part(part, tmp_path / "part.xyz")


def test_step_and_3mf_input_roundtrip(fixtures, tmp_path):
    from threedps.brief import normalize_brief
    from threedps.verify import verify_model

    step = export_part(box(20, 20, 20), tmp_path / "cube.step", fmt="step")
    m = load_mesh(step)
    assert m.is_watertight
    assert m.extents.max() == pytest.approx(20, abs=0.05)
    brief = normalize_brief({"use_case": "household", "material": "pla"})
    report = verify_model(step, brief, out_dir=tmp_path / "step_verify", slice_enabled=False, preview=False)
    assert report["verdict"] == "PASS (static)", report["findings"]
    assert report["lint"]["passed"] is True

    # 3MF roundtrip (needs lxml)
    m3 = load_mesh(fixtures["cube"])
    three_mf = tmp_path / "cube.3mf"
    m3.export(str(three_mf))
    m_loaded = load_mesh(three_mf)
    assert m_loaded.is_watertight
    report3 = verify_model(three_mf, brief, out_dir=tmp_path / "3mf_verify", slice_enabled=False, preview=False)
    assert report3["verdict"] == "PASS (static)", report3["findings"]


def test_mesh_ops_transform_and_boolean(fixtures, tmp_path):
    res = transform_mesh(fixtures["cube"], tmp_path / "rotated.stl", rotate_xyz_deg=(0, 0, 45), scale=0.5)
    assert (tmp_path / "rotated.stl").exists()
    m = load_mesh(res["output"])
    assert m.extents.max() == pytest.approx(20 * 0.5 * math.sqrt(2), rel=0.05) or max(m.extents) <= 15
    # boolean difference: cube minus smaller cube
    cutter = "auto"
    small = tmp_path / "small.stl"
    from threedps.helpers import box as hbox, export_part as hexport

    hexport(at(hbox(10, 10, 30), 5, 5, 0), small)
    out = boolean_mesh(fixtures["cube"], small, tmp_path / "cut.stl", op="difference")
    assert out["watertight"] is True
    # cutter spans 5..15 in X/Y and through the cube height: 10*10*20 = 2000 mm3 removed
    assert out["volume_mm3"] == pytest.approx(8000 - 2000, rel=0.01)
    # orient candidate applies and seats at Z=0
    res2 = transform_mesh(fixtures["overhang_t"], tmp_path / "oriented.stl", orient=0)
    m2 = load_mesh(res2["output"])
    assert abs(float(m2.vertices[:, 2].min())) < 1e-6
