"""Regressions for logic gaps found when reviewing the skills."""

import importlib.util
import json
from pathlib import Path

import pytest
import trimesh
import yaml

from threedps import helpers
from threedps import paths as pths
from threedps.brief import BriefError, apply_config_defaults, calibration_for, normalize_brief
from threedps.cli import main
from threedps.coupon import generate_coupon, record_calibration
from threedps.lightweight import voronoi_lighten
from threedps.mesh import analyze_mesh, load_mesh
from threedps.rules import evaluate

ROOT = Path(__file__).resolve().parents[1]
SKILLS = sorted((ROOT / "skills").glob("*/SKILL.md"))


def _block(path, size):
    mesh = trimesh.creation.box(extents=size)
    mesh.apply_translation([s / 2 for s in size])
    mesh.export(str(path))
    return path


def _evaluate(fixtures, raw, config=None, fixture="cube"):
    brief = apply_config_defaults(normalize_brief(raw), config or {})
    report = evaluate(brief, analyze_mesh(load_mesh(fixtures[fixture])), config=config or {})
    return report, {f["id"]: f for f in report["findings"]}


# --- skills ---------------------------------------------------------------


@pytest.mark.parametrize("path", SKILLS, ids=lambda p: p.parent.name)
def test_skill_frontmatter_is_strict_yaml(path):
    meta = yaml.safe_load(path.read_text().split("---")[1])
    assert meta["name"] == path.parent.name
    assert 0 < len(meta["description"]) <= 1024


def test_shared_reference_copies_match():
    name = "references/materials-and-use-cases.md"
    assert (ROOT / "skills/make-stl" / name).read_text() == (ROOT / "skills/verify-print" / name).read_text()


# --- lightweighting -------------------------------------------------------


def test_lighten_keeps_solid_part_without_net_saving(tmp_path):
    base = _block(tmp_path / "thick.stl", (80, 80, 20))
    info = voronoi_lighten(base, tmp_path / "out.stl", target_reduction=0.5, max_reduction=0.65, cell_mm=16)
    assert info["cutouts_applied"] == 0
    assert info["estimated_print"]["lightened_g"] > info["estimated_print"]["baseline_g"]
    assert "No clear material saving" in info["reason"]
    assert load_mesh(tmp_path / "out.stl").volume == pytest.approx(80 * 80 * 20, rel=1e-3)


def test_lighten_still_cuts_thin_plates(tmp_path):
    base = _block(tmp_path / "plate.stl", (80, 80, 5))
    info = voronoi_lighten(base, tmp_path / "out.stl", target_reduction=0.5, max_reduction=0.65, cell_mm=16)
    assert info["cutouts_applied"] > 0
    assert info["estimated_print"]["saving_fraction"] >= 0.10


# --- brief ----------------------------------------------------------------


@pytest.mark.parametrize(
    "raw, hint",
    [
        ({"safety_catagory": "mains"}, "safety_category"),
        ({"suports_allowed": True}, "supports_allowed"),
        ({"clearances": [{"name": "lid", "kind": "snug", "desinged_mm": 0.1}]}, "designed_mm"),
        ({"calibration_overrides": {"max_overhang": 60}}, "max_overhang_deg"),
    ],
)
def test_misspelled_fields_are_rejected(raw, hint):
    with pytest.raises(BriefError, match=f"Did you mean '{hint}'"):
        normalize_brief(raw)


# --- load -----------------------------------------------------------------


def test_mechanical_load_needs_load_information(fixtures):
    for raw, fid in (({}, "LOAD-003"), ({"load": "static"}, "LOAD-002")):
        report, ids = _evaluate(fixtures, {"use_case": "mechanical-load", "material": "petg", **raw})
        assert ids[fid]["severity"] == "warning"
        assert report["verdict"].startswith("CAUTION")
    report, _ = _evaluate(
        fixtures, {"use_case": "mechanical-load", "material": "petg", "load": "static", "load_direction": "xy"}
    )
    assert report["verdict"].startswith("PASS")


# --- material -------------------------------------------------------------


def test_unsuitable_default_material_is_not_used_silently(fixtures):
    config = {"defaults": {"material": "pla"}}
    report, ids = _evaluate(fixtures, {"use_case": "outdoor"}, config)
    assert report["material"] == "asa"
    assert ids["MAT-008"]["severity"] == "warning"
    report, ids = _evaluate(fixtures, {"use_case": "household"}, config)
    assert report["material"] == "pla" and "MAT-008" not in ids
    report, ids = _evaluate(fixtures, {"use_case": "outdoor", "material": "pla"}, config)
    assert report["material"] == "pla" and ids["MAT-002"]["severity"] == "error"


def test_recommendation_respects_environment(fixtures):
    assert _evaluate(fixtures, {"use_case": "decorative", "environment": "outdoor"})[0]["material"] == "petg"
    assert _evaluate(fixtures, {"use_case": "household", "max_service_temp_c": 80})[0]["material"] == "asa"


def test_pc_outdoor_gets_uv_warning(fixtures):
    _, ids = _evaluate(fixtures, {"use_case": "mechanical-load", "material": "pc", "environment": "outdoor"})
    assert ids["MAT-002"]["severity"] == "warning"


# --- helpers --------------------------------------------------------------


def test_helpers_accept_negative_coordinates():
    moved = helpers.bounding_box_mm(helpers.at(helpers.box(10, 10, 10), -5, -6, -7))
    assert moved["min"] == [-5.0, -6.0, -7.0]
    disc = helpers.cylinder(40, 5)
    assert helpers.hole(disc, 3.4, -10, -5).volume < disc.volume
    block = helpers.box(20, 20, 20, centered_xy=True)
    assert helpers.teardrop_hole(block, 4, -3, 0).volume < block.volume
    with pytest.raises(ValueError):
        helpers.hole(disc, -3.4, 0, 0)


@pytest.mark.parametrize("hole_d", [3.4, 8.0])
def test_l_bracket_prints_without_supports(tmp_path, hole_d):
    part = helpers.l_bracket(60, 40, 20, 5, hole_d=hole_d)
    mesh = load_mesh(helpers.export_part(part, tmp_path / "bracket.stl"))
    metrics = analyze_mesh(mesh, overhang_limit_deg=45)
    assert metrics["watertight"] and metrics["body_count"] == 1
    assert metrics["overhang"]["area_mm2"] == 0
    # A screw of the full diameter passes through the upright only.
    centre_z = 5 + (40 - 5) / 2
    r = hole_d / 2 - 0.05
    points = [[2.5, 10, centre_z], [2.5, 10 + r, centre_z], [2.5, 10 - r, centre_z], [2.5, 10, centre_z - r]]
    assert not mesh.contains(points).any()
    assert mesh.contains([[30, 10, 2.5], [2.5, 10, 38]]).all()


def test_l_bracket_rejects_hole_that_would_cut_the_base():
    with pytest.raises(ValueError, match="upright"):
        helpers.l_bracket(60, 10, 20, 5, hole_d=6)


# --- calibration and fits -------------------------------------------------


def test_calibration_is_kept_per_material_and_nozzle():
    cfg = record_calibration(pths.default_config(), max_overhang_deg=65, material="PLA")
    cal = cfg["calibration"]
    assert calibration_for(cal, "pla", 0.4)["max_overhang_deg"] == 65
    assert "max_overhang_deg" not in calibration_for(cal, "petg", 0.4)
    assert "max_overhang_deg" not in calibration_for(cal, "pla", 0.6)
    pths.save_config(cfg)
    assert calibration_for(pths.load_config()["calibration"], "pla", 0.4)["max_overhang_deg"] == 65


def test_calibration_defaults_to_workshop_material():
    cfg = pths.default_config()
    cfg["defaults"]["material"] = "petg"
    cfg["printer"]["nozzle_mm"] = 0.6
    cfg = record_calibration(cfg, flow_multiplier=0.97)
    assert cfg["calibration"]["profiles"] == {"petg@0.6": {"flow_multiplier": 0.97}}


def test_old_shared_calibration_respects_its_material_tag():
    cal = {
        "max_overhang_deg": 65,
        "clearance_mm": {"snug": 0.2},
        "measurements": [{"material": "pla", "max_overhang_deg": 65}, {"clearance_kind": "snug", "measured_mm": 0.2}],
    }
    petg = calibration_for(cal, "petg", 0.4)
    assert "max_overhang_deg" not in petg
    assert petg["clearance_mm"] == {"snug": 0.2}  # untagged values stay shared
    assert calibration_for(cal, "pla", 0.4)["max_overhang_deg"] == 65


def test_designed_and_measured_clearances(fixtures):
    def ids(entry, config=None):
        raw = {"use_case": "household", "material": "pla", "clearances": [{"name": "lid", "kind": "snug", **entry}]}
        return _evaluate(fixtures, raw, config)[1]

    assert "designed" in ids({"designed_mm": 0.1})["FIT-0-CAL"]["message"]
    assert not any(i.startswith("FIT") for i in ids({"designed_mm": 0.1, "measured_mm": 0.12}))
    assert ids({"designed_mm": 0.1, "measured_mm": 0.0})["FIT-0"]["severity"] == "error"
    calibrated = {"calibration": {"profiles": {"pla@0.4": {"clearance_mm": {"snug": 0.25}}}}}
    assert not any(i.startswith("FIT") for i in ids({"designed_mm": 0.25}, calibrated))


def test_coupon_sockets_match_their_stated_clearance(tmp_path):
    info = generate_coupon(tmp_path / "coupon.stl")
    plate, peg = sorted(load_mesh(info["file"]).split(), key=lambda m: -m.volume)
    assert peg.extents[0] == pytest.approx(info["fit_peg"]["diameter_mm"], abs=0.02)
    section = plate.section(plane_origin=[0, 0, 1.5], plane_normal=[0, 0, 1])
    loops = [loop for loop in section.discrete]
    for socket in info["fit_sockets"]:
        loop = next(p for p in loops if abs(p[:, 0].mean() - socket["x"]) < 0.5 and abs(p[:, 1].mean() - socket["y"]) < 0.5)
        gap = ((loop[:, 0].max() - loop[:, 0].min()) - info["fit_peg"]["diameter_mm"]) / 2
        assert gap == pytest.approx(socket["clearance_mm"], abs=0.02)


# --- fields that used to be ignored ---------------------------------------


def test_moving_parts_and_cosmetic_priority_have_an_effect(fixtures):
    raw = {"use_case": "household", "material": "pla", "moving_parts": ["hinge"]}
    assert "MOVE-001" in _evaluate(fixtures, raw)[1]
    raw["clearances"] = [{"name": "hinge", "kind": "rotating", "designed_mm": 0.3}]
    assert "MOVE-001" not in _evaluate(fixtures, raw)[1]
    raw = {"use_case": "household", "material": "pla", "supports_allowed": True, "cosmetic_priority": "high"}
    assert "COS-001" in _evaluate(fixtures, raw, fixture="overhang_t")[1]
    assert "COS-001" not in _evaluate(fixtures, {**raw, "cosmetic_priority": "low"}, fixture="overhang_t")[1]


# --- draft preview and split budgets --------------------------------------


def test_preview_draws_a_draft_without_verifying(fixtures, capsys):
    assert main(["preview", str(fixtures["cube"]), "--json"]) == 0
    images = json.loads(capsys.readouterr().out)
    assert Path(images["jpg"]).name == "draft.jpg"
    assert "NOT VERIFIED" in Path(images["html"]).read_text()
    assert not (Path(images["jpg"]).parent / "report.json").exists()


def test_verify_checks_budget_across_pieces(tmp_path, capsys):
    a, b = (_block(tmp_path / f"part_{n}.stl", (20, 20, 20)) for n in "ab")
    brief = tmp_path / "brief.json"

    def run(limit):
        brief.write_text(json.dumps({"use_case": "household", "material": "pla", "max_material_g": limit}))
        rc = main(["verify", str(a), str(b), "--no-slice", "--no-renders", "--json"])
        return rc, json.loads(capsys.readouterr().out)

    rc, data = run(100)
    assert rc == 0 and data["combined"]["problems"] == []
    each = data["pieces"][0]["material_report"]["estimated"]["total_g"]
    assert data["combined"]["total_g"] == pytest.approx(2 * each, abs=0.02)
    rc, data = run(each * 1.5)  # each piece fits, both together do not
    assert rc == 1
    assert data["combined"]["verdict"].startswith("CAUTION")
    assert data["combined"]["problems"][0]["field"] == "max_material_g"


# --- eval runner ----------------------------------------------------------


def _runner():
    spec = importlib.util.spec_from_file_location("eval_run", ROOT / "evals/run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_eval_cases_are_all_runnable():
    runner = _runner()
    cases = runner.load_cases()
    assert len(cases) == len(list((ROOT / "evals/cases").glob("*.md")))
    assert all(c["prompt"] and c["expected"] for c in cases)
    assert set(runner.FIXTURES) <= {c["id"] for c in cases}


def test_eval_runner_grades_with_a_judge(tmp_path):
    runner = _runner()
    judge = """python3 -c 'print("reasoning\\n{\\"pass\\": true, \\"reasons\\": []}")'"""
    args = ["--agent", "cat", "--judge", judge, "--case", "05", "--out", str(tmp_path)]
    assert runner.main(args) == 0
    result = json.loads((tmp_path / "results.json").read_text())
    assert result[0]["pass"] is True
    assert (tmp_path / "05-broken-mesh/workspace/bracket.stl").exists()
