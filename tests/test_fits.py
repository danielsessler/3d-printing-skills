"""Gaps measured between assembled parts, collisions, movements and hardware holes."""

from __future__ import annotations

import json

import pytest
import trimesh

from threedps.brief import BriefError, normalize_brief
from threedps.cli import main
from threedps.fits import check_assembly, measure_gap
from threedps.hardware import bearing, screw_hole_diameter
from threedps.helpers import box, cylinder, export_assembled, nut_pocket, screw_hole


def block(size, at):
    return trimesh.creation.box(size, transform=trimesh.transformations.translation_matrix(at))


def rod(diameter, height, at=(0, 0, 0)):
    return trimesh.creation.cylinder(diameter / 2, height, sections=96, transform=trimesh.transformations.translation_matrix(at))


def cut(a, *others):
    return trimesh.boolean.difference([a, *others], engine="manifold")


def plate_with_hole(diameter):
    return cut(block((40, 40, 10), (0, 0, 5)), rod(diameter, 40))


def tray_and_lid(lip_x=45.5, lip_y=25.5):
    tray = cut(block((50, 30, 20), (0, 0, 10)), block((46, 26, 20), (0, 0, 12)))
    lid = trimesh.boolean.union([block((50, 30, 2), (0, 0, 21)), block((lip_x, lip_y, 3), (0, 0, 18.6))], engine="manifold")
    return {"tray": tray, "lid": lid}


JOINT = {"name": "lid", "kind": "removable", "designed_mm": 0.25, "between": ["lid", "tray"], "axis": "z"}
LIFT = {"kind": "slide", "part": "lid", "axis": "z", "amount": 20}


@pytest.mark.parametrize(("pin", "gap"), [(10, 0.25), (10.5, 0.0), (10.6, -0.05)])
def test_gap_of_a_pin_in_a_hole(pin, gap):
    assert measure_gap(rod(pin, 30), plate_with_hole(10.5), "z")["gap_mm"] == pytest.approx(gap, abs=0.01)


def test_off_centre_pin_keeps_its_real_clearance():
    found = measure_gap(rod(10, 30, (0.2, 0, 0)), plate_with_hole(10.5), "z")
    assert found["gap_mm"] == pytest.approx(0.25, abs=0.06)
    assert found["off_center"]


def test_cone_hinge_is_measured_along_its_slope():
    outer = cut(block((30, 30, 10), (0, 0, 5)), trimesh.creation.revolve([(0, 0), (5, 0), (15, 10), (0, 10)], sections=96))
    inner = trimesh.creation.revolve([(0, 0.6), (5, 0.6), (14.4, 10), (0, 10)], sections=96)
    assert measure_gap(inner, outer, "z")["gap_mm"] == pytest.approx(0.6 / 2**0.5, abs=0.03)


def test_lid_resting_on_the_rim_is_not_a_zero_gap():
    result = check_assembly(tray_and_lid(), [JOINT], [LIFT])
    assert result["joints"][0]["measured"]["gap_mm"] == pytest.approx(0.25, abs=0.01)
    assert result["findings"] == []


def test_one_tight_side_is_found():
    result = check_assembly(tray_and_lid(lip_y=25.84), [JOINT])
    assert result["joints"][0]["measured"]["gap_mm"] == pytest.approx(0.08, abs=0.01)
    assert [(f["id"], f["severity"]) for f in result["findings"]] == [("ASM-0-GAP", "error")]


def test_collision_is_an_error_unless_it_is_a_press_fit():
    parts = tray_and_lid(lip_x=46.2)
    assert "ASM-HIT" in {f["id"] for f in check_assembly(parts, [JOINT])["findings"]}
    press = {"kind": "press", "designed_mm": -0.05, "between": ["pin", "plate"], "axis": "z"}
    assert check_assembly({"pin": rod(10.6, 30), "plate": plate_with_hole(10.5)}, [press])["findings"] == []


def test_movements():
    parts = tray_and_lid()
    sideways = check_assembly(parts, [], [{**LIFT, "axis": "x"}])
    assert sideways["motions"][0]["blocked"]["by"] == "tray"
    door = {"door": block((20, 2, 10), (10, 0, 5)), "post": block((2, 2, 10), (15, 10, 5))}
    turn = {"kind": "turn", "part": "door", "axis": "z", "point": (0, 0, 0)}
    assert check_assembly(door, [], [{**turn, "amount": 90}])["motions"][0]["blocked"]["at"] == pytest.approx(30, abs=6)
    assert check_assembly(door, [], [{**turn, "amount": -90}])["motions"][0]["blocked"] is None


def test_wrong_names_and_open_meshes():
    assert check_assembly(tray_and_lid(), [{**JOINT, "between": ["lid", "box"]}])["findings"][0]["id"] == "ASM-0-PART"
    broken = tray_and_lid()
    broken["lid"] = trimesh.Trimesh(broken["lid"].vertices, broken["lid"].faces[:-2])
    with pytest.raises(ValueError, match="not a closed solid"):
        check_assembly(broken, [])


@pytest.mark.parametrize("joint", [{"between": ["a", "b"]}, {"between": ["a", "b"], "axis": "up"}, {"between": ["a"], "axis": "z"}, {"between": ["a", "a"], "axis": "z"}, {"between": ["a", "b"], "axis": [0, 0, 0]}])
def test_brief_rejects_incomplete_joints(joint):
    with pytest.raises(BriefError):
        normalize_brief({"clearances": [joint]})


def save(folder, parts):
    folder.mkdir()
    for name, mesh in parts.items():
        mesh.export(folder / f"{name}.stl")
    return [str(folder / f"{name}.stl") for name in parts]


def test_fit_command_and_verify_use_the_measured_gap(tmp_path, capsys):
    brief = tmp_path / "brief.json"
    brief.write_text(json.dumps({"material": "pla", "clearances": [JOINT]}))
    good = save(tmp_path / "good", tray_and_lid())
    bad = save(tmp_path / "bad", tray_and_lid(lip_y=25.84))
    assert main(["fit", *good, "--brief", str(brief), "--slide", "lid=z:20"]) == 0
    assert "can slide 20 mm" in capsys.readouterr().out
    assert main(["fit", *bad, "--brief", str(brief)]) == 2
    capsys.readouterr()

    pieces = save(tmp_path / "print", {"tray": tray_and_lid()["tray"]})
    assert main(["verify", *pieces, "--brief", str(brief), "--no-slice", "--no-renders", "--assembled", *bad, "--json"]) == 2
    report = json.loads(capsys.readouterr().out)
    found = {f["id"]: f["message"] for f in report["findings"]}
    assert "ASM-0-GAP" in found
    assert "modelled per-side clearance 0.08" in found["FIT-0"]
    assert main(["verify", *pieces, "--brief", str(brief), "--no-slice", "--no-renders", "--assembled", *good]) == 1
    text = capsys.readouterr().out
    assert "0.25 mm per side in the model" in text
    assert "not one measured in the model" not in text
    assert main(["verify", *pieces, "--brief", str(brief), "--slide", "lid=z:20"]) == 2


def test_hardware_holes(tmp_path, capsys):
    part = screw_hole(box(20, 20, 10), "M3", 10, 10, head="top")
    assert 20 * 20 * 10 - part.volume == pytest.approx(3.14159 / 4 * (3.4**2 * 6.7 + 6.5**2 * 3.3), rel=1e-3)
    pocket = nut_pocket(box(20, 20, 10), "M3", 10, 10, z=7.3)
    assert 4000 - pocket.volume == pytest.approx(5.75**2 * 3**0.5 / 2 * 2.7, rel=1e-3)
    assert screw_hole_diameter("m3", "pilot", horizontal=True) == 2.9
    assert bearing(608)["outer"] == 22
    for call in (lambda: screw_hole(box(9, 9, 2), "M3", 4, 4, head="top"), lambda: screw_hole_diameter("M7"), lambda: screw_hole_diameter("M6", "insert")):
        with pytest.raises(ValueError):
            call()
    assert main(["hardware", "608"]) == 0
    assert "seat 22.2" in capsys.readouterr().out
    assert main(["hardware", "M99"]) == 2
    files = export_assembled({"a": cylinder(5, 5), "b": box(5, 5, 5)}, tmp_path / "asm")
    assert trimesh.load(files[0]).bounds[0][0] == pytest.approx(-2.5, abs=0.01)


def test_petg_may_have_a_wider_gap():
    from threedps.rules import _fit_findings

    def found(material):
        out = []
        _fit_findings(normalize_brief({"clearances": [{"name": "x", "kind": "snug", "designed_mm": 0.18}]}), {}, out, material)
        return out[0]["id"]

    assert (found("pla"), found("petg")) == ("FIT-0", "FIT-0-CAL")
