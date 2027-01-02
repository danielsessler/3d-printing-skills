"""Regressions for wrong verdicts found with realistic parts."""

import json
import re
import time
import tomllib
from pathlib import Path

import build123d as b
import pytest
import trimesh

import threedps
from conftest import write_binary_stl
from threedps import helpers
from threedps import paths as pths
from threedps import slicers
from threedps.brief import normalize_brief
from threedps.cli import main
from threedps.mesh import analyze_mesh, load_mesh
from threedps.report import _change_line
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


# --- printer choice, stale files and output folders -----------------------


def test_slicing_never_guesses_a_printer(printer_profiles, tmp_path, fixtures):
    folder = tmp_path / "profiles" / "machine"
    other = json.loads((folder / "Acme One 0.4 nozzle.json").read_text())
    other.update(name="Zed 0.4 nozzle", printer_model="Zed")
    (folder / "Zed 0.4 nozzle.json").write_text(json.dumps(other))
    printer_profiles["slicer"]["presets"] = {}
    result = slicers.slice_model(fixtures["cube"], tmp_path / "out", config=printer_profiles, material_key="petg")
    assert result["available"] is False
    assert "No printer is set" in result["error"]


def test_configured_printer_is_kept_for_another_nozzle(printer_profiles, tmp_path, fixtures, monkeypatch):
    monkeypatch.setattr(slicers, "_slice_bambu_family", lambda *a, **k: {"failed": False, "warnings": [], "used": a[4]})
    monkeypatch.setattr(slicers, "_finalize_staged_outputs", lambda stage, out, result: result)
    result = slicers.slice_model(
        fixtures["cube"], tmp_path / "out", config=printer_profiles, material_key="petg", nozzle_mm=0.6, layer_height_mm=0.3
    )
    assert result["used"]["machine"] == "Acme One 0.6 nozzle"


def test_unsliced_run_removes_old_print_files(fixtures):
    out = pths.default_output_dir(fixtures["cube"])
    old = [out / "ready.3mf", out / "plate_1.gcode", out / "plate_2.gcode", out / "coupon" / "ready.3mf"]
    for path in old:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("old")
    main(["verify", str(fixtures["cube"]), "--no-slice", "--no-renders"])
    assert not any(path.exists() for path in old)


def test_formats_with_the_same_name_do_not_share_results(tmp_path):
    folders = {pths.default_output_dir(tmp_path / f"cube.{ext}") for ext in ("stl", "obj", "ply", "step", "stp", "3mf")}
    assert len(folders) == 6
    assert pths.default_output_dir(tmp_path / "cube.stl").name == "cube"


def test_brief_from_the_old_shared_folder_is_still_found(tmp_path, capsys):
    """It may hold a safety gate."""
    model = tmp_path / "cube.obj"
    _block(20, 20, 20).export(model)
    shared = tmp_path / "3dps-output" / "cube"
    shared.mkdir(parents=True)
    (shared / "brief.json").write_text(json.dumps({"use_case": "food-contact"}))

    def use_case():
        main(["verify", str(model), "--no-slice", "--no-renders", "--json"])
        return json.loads(capsys.readouterr().out)["brief"]["use_case"]

    (shared / "report.json").write_text(json.dumps({"file": str(model.resolve())}))
    assert use_case() == "food-contact"
    (shared / "report.json").write_text(json.dumps({"file": "another model"}))
    assert use_case() == "household"


# --- improvement list and comparison --------------------------------------


def test_support_fixes_always_ask(tmp_path, capsys):
    main(["setup", "preferences", "--improvements", "auto"])
    cap = helpers.box(6, 6, 20, centered_xy=True) + helpers.at(helpers.box(30, 30, 4, centered_xy=True), 0, 0, 19.9)
    path = helpers.export_part(cap, tmp_path / "cap.stl")
    capsys.readouterr()
    main(["verify", str(path), "--no-slice", "--no-renders", "--json"])
    report = json.loads(capsys.readouterr().out)
    supports = [i for i in report["improvements"] if i["id"].startswith("SUP-")]
    assert supports and all(i["needs_user"] for i in supports)


def test_fewer_walls_are_not_called_strong_enough(fixtures, capsys):
    main(["verify", str(fixtures["cube"]), "--no-slice", "--no-renders"])
    out = capsys.readouterr().out
    assert "0.84 mm of solid shell, less than the 1.2 mm wall minimum" in out
    assert "strength floor" not in out


def test_comparison_says_when_it_cannot_match_the_sliced_total():
    change = {"basis": "estimated", "saved_g": 1.0, "saved_pct": 10.0, "from_g": 10.0, "to_g": 9.0}
    assert "not comparable with the sliced total" in _change_line("Since last run", change, True)
    assert _change_line("Since last run", change, False).endswith("[estimated]")


def test_cutout_shape_aliases_work_on_the_command_line(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _block(40, 40, 3).export(tmp_path / "plate.stl")
    assert main(["lighten", "plate.stl", "-o", "light.stl", "--shape", "hexagonal", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["cutout_shape"] == "hexagon"
    assert main(["init-job", "job", "--cutout-shape", "Voronoi"]) == 0
    assert json.loads((tmp_path / "print-jobs/job/brief.json").read_text())["cutout_shape"] == "organic"
    assert main(["lighten", "plate.stl", "-o", "light.stl", "--shape", "star"]) == 2


# --- size and units -------------------------------------------------------


def test_declared_size_is_checked():
    metrics = analyze_mesh(_block(2, 1, 0.5))
    found = _ids(metrics, size_mm=[25.4, 50.8, 12.7])["SIZE-001"]
    assert found["severity"] == "error" and "inches" in found["message"]
    metrics = analyze_mesh(_block(50, 25, 12))
    assert "SIZE-001" not in _ids(metrics, size_mm=[12, 50, 25.2])
    assert "exported in" not in _ids(metrics, size_mm=[12, 50, 30])["SIZE-001"]["message"]


def test_small_unitless_models_need_a_size_confirmation(tmp_path, capsys):
    path = tmp_path / "small.stl"
    _block(6, 6, 6).export(path)

    def ids(**raw):
        report = verify_model(path, {"material": "pla", **raw}, pths.default_config(), slice_enabled=False)
        return {f["id"] for f in report["findings"]}

    assert "SIZE-002" in ids()
    assert "SIZE-002" not in ids(size_mm=[6, 6, 6])


# --- damaged input and large models ---------------------------------------


@pytest.mark.parametrize("content", [b"{broken", b"\xff\xfe{", b"[1, 2]"])
def test_unreadable_config_is_reported_and_backed_up(fixtures, capsys, content):
    path = pths.config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    assert main(["verify", str(fixtures["cube"]), "--no-slice", "--no-renders"]) in (0, 1)
    assert "default settings are used" in capsys.readouterr().err
    main(["doctor", "--json"])
    checks = {c["name"]: c for c in json.loads(capsys.readouterr().out)["checks"]}
    assert checks["config_readable"]["ok"] is False
    main(["setup", "preferences", "--improvements", "ask"])
    assert [p.read_bytes() for p in path.parent.glob("*.corrupt-*")] == [content]
    assert pths.config_problem() is None


def test_config_ignores_wrong_types_and_keeps_slicer_details():
    path = pths.config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "printer": {"name": 5, "nozzle_mm": "abc", "enclosed": "yes"},
                "slicer": {"backend": 7, "version": "2.0", "profile_roots": ["/p"], "presets": {"machine": 3, "process": "P"}},
            }
        )
    )
    config = pths.load_config()
    assert config["printer"] == pths.default_config()["printer"]
    assert config["slicer"]["backend"] is None
    assert config["slicer"]["presets"] == {"process": "P"}
    assert config["slicer"]["version"] == "2.0" and config["slicer"]["profile_roots"] == ["/p"]


def test_damaged_briefs_and_models_give_clear_errors(tmp_path, fixtures, capsys):
    brief = tmp_path / "damaged.json"
    brief.write_bytes(b"\xff\xfe")
    assert main(["verify", str(fixtures["cube"]), "--brief", str(brief), "--no-slice"]) == 2
    assert "Invalid JSON in brief" in capsys.readouterr().err
    nan = float("nan")
    path = write_binary_stl(tmp_path / "nan.stl", [((nan, 0, 0), (1, 0, 0), (0, 1, 0)), ((0, 0, 0), (1, 0, 0), (0, 1, 0))])
    assert main(["verify", str(path), "--no-slice"]) == 2
    assert "invalid coordinates" in capsys.readouterr().err


def test_large_models_are_measured_quickly():
    mesh = trimesh.creation.icosphere(subdivisions=7, radius=30)  # 330,000 triangles
    started = time.monotonic()
    thin = analyze_mesh(mesh)["thin_walls"]
    assert time.monotonic() - started < 15  # took over 20 s with a general ray caster
    assert thin["samples"] > 1000


def test_narrow_groove_that_ends_between_ribs_is_a_bridge():
    """Found with a ribbed knob: the verdict depended on how the ribs lined up with the groove."""
    import numpy as np

    from threedps.helpers import as_mesh, at, box, prism
    from threedps.mesh import analyze_mesh

    for turn in (0.0, 2.5, 5.0):
        angles = [np.radians(5 * i + turn + side) for i in range(72) for side in (-1.25, 1.25)]
        radii = [12.5 if i % 2 else 11.7 for i in range(72) for _ in range(2)]
        ribbed = prism([(r * np.cos(a), r * np.sin(a)) for r, a in zip(radii, angles)], 14, axis="z")
        facts = analyze_mesh(as_mesh(ribbed - at(box(13, 1.6, 0.8), 2, -0.8, 0)))["overhang"]
        assert facts["area_mm2"] == 0 and len(facts["bridges"]) == 1, turn
    # A lip without a wall on its other side still needs support.
    lip = analyze_mesh(as_mesh(box(20, 20, 20) + at(box(30, 20, 3), 0, 0, 17)))["overhang"]
    assert lip["area_mm2"] > 150


def test_press_fit_may_overlap_and_loose_fit_does_not_nag(tmp_path):
    from conftest import write_box_stl
    from threedps.brief import BriefError, normalize_brief
    from threedps.verify import verify_model

    part = write_box_stl(tmp_path / "part.stl", 0, 0, 0, 20, 20, 20)

    def fits(kind, gap):
        brief = normalize_brief({"material": "petg", "clearances": [{"name": "x", "kind": kind, "designed_mm": gap}]})
        report = verify_model(part, brief, {}, out_dir=tmp_path / "out", slice_enabled=False)
        return {f["id"]: f["severity"] for f in report["findings"] if f["id"].startswith("FIT")}

    assert fits("press", -0.05) == {"FIT-0-CAL": "warning"}
    assert fits("press", -0.3) == {"FIT-0": "error"}
    assert fits("loose", 1.5) == {}
    assert fits("loose", 0.1) == {"FIT-0": "error"}
    with pytest.raises(BriefError, match="press"):
        normalize_brief({"clearances": [{"name": "x", "kind": "sliding", "designed_mm": -0.05}]})


def test_small_arches_print_without_supports_but_tips_and_big_holes_do_not():
    """Found with openwork petals: 365 rounded tops of 1 mm added up to 381 mm² and a FAIL."""
    import build123d as b
    from threedps.helpers import as_mesh, at, box
    from threedps.mesh import analyze_mesh

    def facts(shape):
        return analyze_mesh(as_mesh(shape), overhang_limit_deg=45)["overhang"]

    def plate(diameter, n=5):
        wall = box(100, 6, 30)
        for i in range(n):
            wall -= at(b.Rot(90, 0, 0) * b.Cylinder(diameter / 2, 20), 10 + 20 * i, 3, 15)
        return wall

    small, big = facts(plate(4)), facts(plate(12))
    assert small["area_mm2"] == 0 and small["small_arch_area_mm2"] > 50
    assert big["area_mm2"] > 200 and big["patches"] == 5 and big["small_arch_area_mm2"] == 0
    # A narrow cone hanging from a ceiling starts in the air.
    hanging = box(20, 20, 20) + at(box(20, 20, 3), 20, 0, 17) + at(b.Cone(0.5, 2, 8), 30, 10, 13)
    assert facts(hanging)["small_arch_area_mm2"] == 0


def test_estimate_follows_real_slices():
    """Grams from Bambu Studio, PLA. The old estimate promised up to four times the real saving."""
    from threedps.helpers import as_mesh, box, tray
    from threedps.mesh import analyze_mesh
    from threedps.rules import estimate_material

    slices = {
        "cube": (box(60, 60, 60), (46.3, 63.9, 101.8)),
        "plate": (box(80, 80, 3), (14.9, 15.5, 17.1)),
        "tray": (tray(80, 50, 30), (28.5, 28.5, 28.5)),
    }
    for name, (shape, grams) in slices.items():
        facts = analyze_mesh(as_mesh(shape))
        got = [
            estimate_material(facts, "pla", nozzle_mm=0.4, perimeters=walls, infill_pct=infill)["part_g"]
            for walls, infill in ((2, 10), (3, 15), (4, 30))
        ]
        assert got == pytest.approx(grams, rel=0.14), name


def test_engraved_text_is_not_a_thin_wall(tmp_path):
    """Found with a labelled lid: the gaps between 0.6 mm deep letters counted as thin walls."""
    from threedps.brief import normalize_brief
    from threedps.helpers import at, box, export_part
    from threedps.verify import verify_model

    text = (ROOT / "skills/make-stl/references/build123d-cookbook.md").read_text()
    recipe = next(code for code in re.findall(r"```python\n(.*?)```", text, re.S) if "FontStyle" in code)
    scope = {"box": box, "at": at}
    exec(recipe, scope)
    brief = normalize_brief({"material": "petg"})
    for name in ("top", "front"):
        part = export_part(scope[name], tmp_path / f"{name}.stl")
        report = verify_model(part, brief, {}, out_dir=tmp_path / name, slice_enabled=False)
        assert not [f["id"] for f in report["findings"] if f["severity"] == "error"], name
    # Other machines have other fonts, and wide round letters have tops longer than a small arch.
    for width in (6, 12, 30):
        groove = box(60, 6, 30) - at(b.Rot(90, 0, 0) * helpers.cylinder(width, 2), 30, 0.6, 15)
        overhang = analyze_mesh(helpers.as_mesh(groove), overhang_limit_deg=45)["overhang"]
        assert overhang["area_mm2"] == 0, width
    deep = box(60, 9, 30) - at(b.Rot(90, 0, 0) * helpers.cylinder(30, 9), 30, 6, 15)
    assert analyze_mesh(helpers.as_mesh(deep), overhang_limit_deg=45)["overhang"]["area_mm2"] > 20
    # A thin bar hanging between two walls is not a ledge of its own flat underside.
    for turn in (0, 15, 30):
        bar = at(b.Rot(0, 90, 0) * b.Rot(0, 0, turn) * helpers.cylinder(3, 62), 4, 10, 30)
        frame = box(5, 20, 40) + at(box(5, 20, 40), 65) + bar
        facts = analyze_mesh(helpers.as_mesh(frame), overhang_limit_deg=45)["overhang"]
        assert facts["small_arch_area_mm2"] == 0 and facts["area_mm2"] + facts["bridge_area_mm2"] > 90, turn
    # A real wall that is too thin is still found, also when it stands next to text.
    fin = export_part(scope["top"] + at(box(0.3, 30, 15), 2, 0, 5), tmp_path / "fin.stl")
    report = verify_model(fin, brief, {}, out_dir=tmp_path / "fin", slice_enabled=False)
    assert "WALL-001" in {f["id"] for f in report["findings"] if f["severity"] == "error"}
