"""Regressions for wrong verdicts found with realistic parts."""

import json
import re
import tomllib
from pathlib import Path

import build123d as b
import pytest
import trimesh

import threedps
from threedps import helpers
from threedps import paths as pths
from threedps import slicers
from threedps.brief import normalize_brief
from threedps.cli import main
from threedps.mesh import analyze_mesh, load_mesh
from threedps.rules import estimate_material, evaluate
from threedps.verify import _clears_blocked_areas, verify_model

ROOT = Path(__file__).resolve().parents[1]
CORNER = [[(0, 0), (18, 0), (18, 28), (0, 28)]]


def _metrics(shape, tmp_path, **kwargs):
    return analyze_mesh(load_mesh(helpers.export_part(shape, tmp_path / "part.stl")), **kwargs)


def _ids(metrics, config=None, **raw):
    brief = normalize_brief({"use_case": "household", "material": "petg", **raw})
    return {f["id"]: f for f in evaluate(brief, metrics, config=config)["findings"]}


def _block(x, y, z):
    return trimesh.creation.box(extents=(x, y, z))


# --- rounded parts --------------------------------------------------------


@pytest.mark.parametrize(
    "shape",
    [b.Sphere(20), b.Cone(20, 0, 30), b.fillet(b.Box(40, 30, 20).edges(), 3)],
    ids=["sphere", "cone", "rounded box"],
)
def test_rounded_parts_are_closed_solids(tmp_path, shape):
    path = tmp_path / "part.stl"
    b.export_stl(shape, str(path))  # raw CAD export, as other tools write it
    metrics = analyze_mesh(load_mesh(path))
    assert metrics["is_volume"] and metrics["body_count"] == 1
    assert "MESH-001" not in _ids(metrics)
    helpers.export_part(shape, path)
    assert trimesh.load(path).is_watertight


def test_real_defects_are_still_reported(fixtures):
    for name in ("missing_face", "flipped"):
        mesh = load_mesh(fixtures[name])
        assert not mesh.metadata.get("slivers_removed")
        assert "MESH-001" in _ids(analyze_mesh(mesh))


# --- bridges and cantilevers ----------------------------------------------


def _on_legs(length, gap):
    leg = helpers.box(5, 20, 20)
    return leg + helpers.at(leg, 5 + gap) + helpers.at(helpers.box(length, 20, 4), 0, 0, 19.9)


@pytest.mark.parametrize(
    "shape",
    [
        helpers.box(6, 6, 20, centered_xy=True) + helpers.at(helpers.box(19, 19, 4, centered_xy=True), 0, 0, 19.9),
        helpers.cylinder(6, 20) + helpers.at(helpers.cylinder(19, 4), 0, 0, 19.9),
        helpers.box(4, 20, 20) + helpers.box(20, 4, 20) + helpers.at(helpers.box(20, 20, 4), 0, 0, 19.9),
    ],
    ids=["square cap", "round cap", "corner shelf"],
)
def test_ceilings_with_free_edges_are_overhangs(tmp_path, shape):
    metrics = _metrics(shape, tmp_path)
    assert metrics["overhang"]["bridges"] == []
    assert metrics["overhang"]["area_mm2"] > 200
    assert "SUP-002" in _ids(metrics)


@pytest.mark.parametrize(
    "shape, span",
    [
        (_on_legs(20, 10), 10),
        (_on_legs(40, 30), 30),
        (helpers.box(20, 20, 10) - helpers.at(helpers.cylinder(12, 6), 10, 10, -1), 12),
        (helpers.box(40, 15, 20) - helpers.at(helpers.box(36, 11, 16), 2, 2, 2), 11),
    ],
    ids=["short", "long", "round pocket", "closed box"],
)
def test_ceilings_held_at_both_ends_are_bridges(tmp_path, shape, span):
    overhang = _metrics(shape, tmp_path)["overhang"]
    assert overhang["area_mm2"] == 0
    assert [round(br["span_mm"]) for br in overhang["bridges"]] == [span]


def test_ring_ceiling_of_counterbore_is_a_bridge(tmp_path):
    shape = helpers.box(20, 20, 10) - helpers.at(helpers.cylinder(8, 4), 10, 10) - helpers.at(helpers.cylinder(4, 12), 10, 10, -1)
    assert _metrics(shape, tmp_path)["overhang"]["area_mm2"] == 0


# --- floors ---------------------------------------------------------------


@pytest.mark.parametrize("floor, severity", [(0.2, "error"), (1.0, "warning"), (1.2, None)])
def test_thin_floors(tmp_path, floor, severity):
    found = _ids(_metrics(helpers.tray(60, 40, 20, wall=2, floor=floor), tmp_path)).get("FLOOR-001")
    assert (found and found["severity"]) == severity


def test_tapering_edges_are_not_thin_floors(tmp_path):
    assert "FLOOR-001" not in _ids(_metrics(b.Cone(20, 0, 30), tmp_path))


# --- printer --------------------------------------------------------------


@pytest.mark.parametrize(
    "x, y, fits", [(230, 250, True), (250, 230, True), (235, 250, True), (236, 250, False), (240, 240, False)]
)
def test_blocked_bed_corner(x, y, fits):
    assert _clears_blocked_areas(_block(x, y, 2), [256, 256, 250], CORNER) is fits


def test_disc_can_avoid_a_blocked_corner():
    disc = trimesh.creation.cylinder(radius=120, height=2)
    assert _clears_blocked_areas(disc, [256, 256, 250], CORNER)


@pytest.fixture
def printer_profiles(tmp_path, monkeypatch):
    root = tmp_path / "profiles"
    printers = ["Acme One 0.4 nozzle", "Acme One 0.6 nozzle"]

    def write(kind, name, **data):
        folder = root / kind
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{name}.json").write_text(json.dumps({"type": kind, "name": name, "instantiation": "true", **data}))

    for name in printers:
        write(
            "machine", name, printer_model="Acme One", printable_height="250",
            printable_area=["0x0", "256x0", "256x256", "0x256"], bed_exclude_area=["0x0", "18x0", "18x28", "0x28"],
        )
    write("process", "0.20mm Standard @Acme", layer_height="0.2", compatible_printers=printers[:1])
    write("process", "0.30mm Standard @Acme 0.6 nozzle", layer_height="0.3", compatible_printers=printers[1:])
    write("filament", "Acme PETG", filament_type=["PETG"], compatible_printers=printers)
    info = {"backend": "bambu-studio", "path": "/bin/true", "profile_roots": [str(root)]}
    monkeypatch.setattr(slicers, "get_slicer", lambda *args, **kwargs: info)
    config = pths.default_config()
    config["printer"].update(name="Acme One", bed_mm=[256, 256, 250])
    config["slicer"].update(
        backend="bambu-studio",
        presets={"machine": printers[0], "process": "0.20mm Standard @Acme", "filament": "Acme PETG"},
    )
    return config


def test_blocked_area_is_read_from_the_machine_preset(printer_profiles, tmp_path):
    assert slicers.bed_exclusions(printer_profiles, "Acme One") == CORNER
    assert slicers.bed_exclusions(printer_profiles, "Other") == []
    assert slicers.bed_exclusions(pths.default_config(), None) == []
    path = tmp_path / "plate.stl"
    _block(240, 240, 3).export(path)
    report = verify_model(path, {"material": "petg"}, printer_profiles, slice_enabled=False)
    assert "BED-006" in {f["id"] for f in report["findings"]}


def test_other_nozzle_size_selects_matching_presets(printer_profiles, tmp_path, fixtures, monkeypatch):
    used = {}

    def fake_slice(binary, stl, out_dir, roots, presets, **kwargs):
        used.update(presets)
        return {"failed": False, "warnings": []}

    monkeypatch.setattr(slicers, "_slice_bambu_family", fake_slice)
    monkeypatch.setattr(slicers, "_finalize_staged_outputs", lambda stage, out, result: result)
    result = slicers.slice_model(
        fixtures["cube"], tmp_path / "out", config=printer_profiles, material_key="petg",
        printer_name="Acme One", nozzle_mm=0.6, layer_height_mm=0.3,
    )
    assert result["available"], result["error"]
    assert used["machine"] == "Acme One 0.6 nozzle"
    assert used["process"] == "0.30mm Standard @Acme 0.6 nozzle"


def test_internal_slicing_errors_do_not_fail_the_model(printer_profiles, tmp_path, fixtures, monkeypatch):
    def broken(*args, **kwargs):
        raise AttributeError("oops")

    monkeypatch.setattr(slicers, "_slice_bambu_family", broken)
    result = slicers.slice_model(
        fixtures["cube"], tmp_path / "out", config=printer_profiles, material_key="petg", printer_name="Acme One"
    )
    assert result["available"] is False and result["failed"] is False
    assert "internal error" in result["error"]


def test_enclosure_warning_depends_on_the_printer(capsys):
    large, small = analyze_mesh(_block(200, 200, 5)), analyze_mesh(_block(40, 40, 5))
    assert "MAT-009" in _ids(large, material="abs")
    assert "MAT-009" not in _ids(small, material="abs")
    assert "MAT-009" in _ids(small, material="pc")
    assert "MAT-009" not in _ids(large, material="petg")
    assert main(["setup", "preferences", "--enclosure", "yes"]) == 0
    assert "MAT-009" not in _ids(large, config=pths.load_config(), material="abs")


# --- estimates, versions and reporting ------------------------------------


@pytest.mark.parametrize(
    "size, sliced_min", [((8, 8, 200), 175.8), ((80, 80, 80), 199.2), ((200, 200, 5), 146.4), ((80, 80, 3), 21.3)]
)
def test_time_estimate_is_near_sliced_time(size, sliced_min):
    """Reference times: Bambu Studio, 0.4 mm nozzle, 0.2 mm layers, PETG, 3 walls, 15% infill."""
    estimate = estimate_material(analyze_mesh(_block(*size)), "petg", nozzle_mm=0.4, perimeters=3, infill_pct=15)
    assert 0.6 < estimate["time_min"] / sliced_min < 1.4


def test_doctor_checks_the_version_a_skill_needs(capsys):
    def check(version):
        main(["doctor", "--require", version, "--json"])
        return next(c for c in json.loads(capsys.readouterr().out)["checks"] if c["name"] == "engine_version")

    assert check(threedps.__version__)["ok"] is True
    assert check("99.0.0")["ok"] is False
    assert main(["doctor", "--require", "newest"]) == 2


def test_skills_require_the_current_engine():
    package = tomllib.loads((ROOT / "skills/setup-3d-printing/package/pyproject.toml").read_text())
    assert package["project"]["version"] == threedps.__version__
    for skill in (ROOT / "skills").glob("*/SKILL.md"):
        assert re.findall(r"doctor --require (\S+)", skill.read_text()) == [threedps.__version__], skill


def test_summary_says_declared_fits_were_not_measured(fixtures, tmp_path, capsys):
    brief = tmp_path / "brief.json"
    entry = {"name": "lid", "kind": "snug", "designed_mm": 0.1}
    for extra, expected in (({}, True), ({"measured_mm": 0.1}, False)):
        brief.write_text(json.dumps({"material": "pla", "clearances": [{**entry, **extra}]}))
        main(["verify", str(fixtures["cube"]), "--brief", str(brief), "--no-slice", "--no-renders"])
        assert ("not one measured in the model: lid" in capsys.readouterr().out) is expected
