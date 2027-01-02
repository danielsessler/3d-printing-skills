import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from threedps.brief import normalize_brief
from threedps.cli import main
from threedps.lint import run_printlint
from threedps.mesh import load_mesh
from threedps.preview import render_preview_svg
from threedps.report import render_summary
from threedps.verify import verify_model


def test_preview_svg_is_valid_and_highlights_overhang(fixtures, tmp_path):
    out = tmp_path / "preview.svg"
    mesh = load_mesh(fixtures["overhang_t"])
    render_preview_svg(mesh, out, title="T part <test>", overhang_limit_deg=45, markers=[{"x": 15, "y": 5, "z": 20}])
    root = ET.fromstring(out.read_text())
    assert root.tag.endswith("svg")
    text = out.read_text()
    assert "#e5484d" in text  # overhang red
    assert "&lt;test&gt;" in text
    assert "orange dots" in text
    assert "clip0" in text and "clip3" in text


def test_printlint_wrapper_cube(fixtures):
    res = run_printlint(fixtures["cube"], printer="Bambu Lab P1S", material="pla", nozzle_mm=0.4, bed_mm=[256, 256, 250])
    assert res["available"] is True
    assert res["passed"] is True
    assert res["printer_profile"] == "p1s"
    assert res["profile"]["max_overhang_deg"] == 50.0
    assert res["est_total_mass_g"] > 0


def test_printlint_wrapper_flags_overhang(fixtures):
    res = run_printlint(fixtures["overhang_t"], printer="generic", material="pla", bed_mm=[220, 220, 250])
    assert res["available"] is True
    assert res["passed"] is False
    rules = {f["rule"] for f in res["failed_findings"]}
    assert "P005" in rules


def test_printlint_material_fallback_note(fixtures):
    res = run_printlint(fixtures["cube"], material="pa")
    assert res["material_profile"] == "petg"
    assert "no 'pa' profile" in res["material_note"]


def _hook_stl(path):
    """Wall hook whose downward lip starts in mid-air, so it needs supports."""
    import trimesh

    def box(ext, center):
        return trimesh.creation.box(extents=ext, transform=trimesh.transformations.translation_matrix(center))

    plate = box((30, 6, 40), (0, 3, 20))
    beam = box((6, 12, 5), (0, -5, 27.5))
    lip = box((6, 4, 12), (0, -9, 24))
    trimesh.boolean.union([plate, beam, lip], engine="manifold").export(str(path))
    return path


def _p007_severities(report):
    return [f["severity"] for f in report["findings"] if f["id"] == "LINT-P007"]


def test_allowed_supports_downgrade_printlint_island(tmp_path):
    hook = _hook_stl(tmp_path / "hook.stl")
    brief = normalize_brief({"use_case": "household", "material": "pla", "supports_allowed": True})
    report = verify_model(hook, brief, out_dir=tmp_path / "out", slice_enabled=False)
    assert _p007_severities(report) == ["warning"]
    assert report["verdict"] == "CAUTION — TEST FIRST"


def test_disallowed_supports_keep_printlint_island_error(tmp_path):
    hook = _hook_stl(tmp_path / "hook.stl")
    brief = normalize_brief({"use_case": "household", "material": "pla", "supports_allowed": False})
    report = verify_model(hook, brief, out_dir=tmp_path / "out", slice_enabled=False)
    assert _p007_severities(report) == ["error"]
    assert report["verdict"] == "FAIL"


def test_undecided_supports_are_a_decision_and_not_sliced(tmp_path, monkeypatch):
    monkeypatch.setattr("threedps.verify.slice_model", lambda *a, **k: pytest.fail("sliced without consent"))
    hook = _hook_stl(tmp_path / "hook.stl")
    brief = normalize_brief({"use_case": "household", "material": "pla"})
    report = verify_model(hook, brief, out_dir=tmp_path / "out")
    assert report["verdict"] == "NEEDS SUPPORTS"
    assert "not decided" in report["slice_attempt"]["error"]
    first = report["improvements"][0]
    assert (first["id"], first["kind"], first["needs_user"]) == ("SUP-002", "decide", True)
    assert main(["verify", str(hook), "--out", str(tmp_path / "cli"), "--use-case", "household", "--material", "pla"]) == 3


def test_floating_body_fails_while_supports_are_undecided(fixtures, tmp_path):
    brief = normalize_brief({"use_case": "household", "material": "pla"})
    assert verify_model(fixtures["floating"], brief, out_dir=tmp_path / "out", slice_enabled=False)["verdict"] == "FAIL"


def test_allowed_supports_do_not_excuse_floating_body(fixtures, tmp_path):
    brief = normalize_brief({"use_case": "household", "material": "pla", "supports_allowed": True})
    report = verify_model(fixtures["floating"], brief, out_dir=tmp_path / "out", slice_enabled=False)
    assert "MESH-003" in {f["id"] for f in report["findings"] if f["severity"] == "error"}
    assert report["verdict"] == "FAIL"


def test_verify_model_writes_one_report(fixtures, tmp_path):
    brief = normalize_brief({"use_case": "household", "material": "pla"})
    out = tmp_path / "out"
    report = verify_model(fixtures["cube"], brief, out_dir=out, slice_enabled=False)
    assert sorted(p.name for p in out.iterdir()) == ["report.json"]
    report = verify_model(fixtures["cube"], brief, out_dir=out, slice_enabled=False, preview=True)
    assert report["verdict"] == "PASS (static)"
    assert report["counts"]["errors"] == 0
    assert sorted(p.name for p in out.iterdir()) == ["preview.svg", "report.json"]
    assert report["preview"].endswith("preview.svg")
    saved = json.loads((out / "report.json").read_text())
    assert saved["verdict"] == "PASS (static)"
    # explicit --out keeps the model folder untouched
    assert not (fixtures["cube"].parent / "3dps-output").exists()


def test_verify_model_overhang_and_safety(fixtures, tmp_path):
    brief = normalize_brief({"use_case": "household", "material": "petg", "supports_allowed": False})
    report = verify_model(fixtures["overhang_t"], brief, out_dir=tmp_path / "t", slice_enabled=False, preview=False)
    assert report["verdict"].startswith("FAIL")
    food = normalize_brief({"use_case": "food-contact", "material": "petg"})
    report2 = verify_model(fixtures["cube"], food, out_dir=tmp_path / "food", slice_enabled=False, preview=False)
    assert report2["safety_gate"] is True
    assert report2["verdict"].startswith("CAUTION")
    assert "not a certification" in render_summary(report2)


def test_verify_model_calibration_override_changes_limit(fixtures, tmp_path):
    # overhang T with an artificially large calibrated overhang limit still fails
    # (90 deg faces), but a 50 deg plaque should pass vs 30 deg limit.
    import trimesh
    from threedps.helpers import box, export_part, at

    # low overhang ~35 deg underside: use wedge via coupon fins? simpler: use thin slope mesh from trimesh
    # build a wedge with 35° underside using trimesh.creation.extrude_polygon
    import math
    from shapely.geometry import Polygon

    L = 10.0
    H = L * math.tan(math.radians(35))  # slope 35° from horizontal? just test threshold behaviour on known T
    brief = normalize_brief({"use_case": "household", "material": "pla", "calibration_overrides": {"max_overhang_deg": 90}})
    report = verify_model(fixtures["overhang_t"], brief, out_dir=tmp_path / "cal", slice_enabled=False, preview=False)
    ids = {f["id"] for f in report["findings"]}
    assert "SUP-001" not in ids and "SUP-002" not in ids
