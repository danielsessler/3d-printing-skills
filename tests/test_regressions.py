import json
import math
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest
import trimesh

from threedps import paths as pths
from threedps.brief import BriefError, apply_config_defaults, normalize_brief
from threedps.cli import main
from threedps.coupon import estimate_coupon_material, generate_coupon, record_calibration
from threedps.data import material_info, materials
from threedps.helpers import (
    box,
    bracket_plate,
    export_part,
    hole,
    l_bracket,
    tray,
)
from threedps.mesh import analyze_mesh, load_mesh
from threedps.mesh_ops import boolean_mesh, transform_mesh
from threedps.rules import TIER_CAUTION, TIER_FAIL, TIER_PASS, TIER_READY, evaluate
from threedps.slicers import (
    ProfileIndex,
    SlicerError,
    _parse_bambu_gcode_header,
    _parse_gcode_config_block,
    _slice_bambu_family,
    _slice_prusa,
    select_filament,
    select_machine,
    select_process,
    validate_json_presets,
)


# ---------------------------------------------------------------------------
# Brief validation / config defaults
# ---------------------------------------------------------------------------

def test_brief_strict_types_and_values():
    assert normalize_brief({"supports_allowed": "false"})["supports_allowed"] is False
    assert normalize_brief({"supports_allowed": "YES"})["supports_allowed"] is True
    with pytest.raises(BriefError):
        normalize_brief({"supports_allowed": "banana"})
    with pytest.raises(BriefError):
        normalize_brief({"coupon_requested": 2})
    with pytest.raises(BriefError):
        normalize_brief({"max_material_g": float("nan")})
    with pytest.raises(BriefError):
        normalize_brief({"nozzle_mm": float("inf")})
    for bad in (2.5, True, "1.5", 0):
        with pytest.raises(BriefError):
            normalize_brief({"quantity": bad})
    with pytest.raises(BriefError):
        normalize_brief([])
    with pytest.raises(BriefError):
        normalize_brief(False)
    assert normalize_brief({"max_service_temp_c": -20})["max_service_temp_c"] == -20.0
    assert normalize_brief({"efficiency_priority": " Material "})["efficiency_priority"] == "material"
    assert normalize_brief({"material": " Nylon "})["material"] == "pa"
    with pytest.raises(BriefError):
        normalize_brief({"slicer": "banana"})
    with pytest.raises(BriefError):
        normalize_brief({"calibration_overrides": {"max_overhang_deg": 91}})
    with pytest.raises(BriefError):
        normalize_brief({"clearances": [{"name": "x", "kind": "snug", "measured_mm": -1}]})


def test_config_defaults_fill_unset_and_partial_calibration_merge():
    cfg = pths.default_config()
    cfg["printer"].update({"name": "Config Printer", "bed_mm": [300, 300, 300], "nozzle_mm": 0.6})
    cfg["defaults"].update({"layer_height_mm": 0.3, "material": "petg", "price_per_g": 0.05})
    cfg["calibration"]["clearance_mm"] = {"snug": 0.2, "sliding": 0.35}
    b = normalize_brief({"use_case": "household"})
    merged = apply_config_defaults(b, cfg)
    assert merged["printer"] == "Config Printer"
    assert merged["bed_mm"] == [300.0, 300.0, 300.0]
    assert merged["nozzle_mm"] == 0.6
    assert merged["layer_height_mm"] == 0.3
    assert merged["material"] == "petg"
    assert merged["material_cost_per_g"] == 0.05
    assert merged["calibration_overrides"]["clearance_mm"] == {"snug": 0.2, "sliding": 0.35}

    explicit = normalize_brief(
        {
            "nozzle_mm": 0.4,
            "layer_height_mm": 0.2,
            "material": "pla",
            "calibration_overrides": {"clearance_mm": {"snug": 0.4}},
        }
    )
    merged2 = apply_config_defaults(explicit, cfg)
    assert merged2["nozzle_mm"] == 0.4
    assert merged2["layer_height_mm"] == 0.2
    assert merged2["material"] == "pla"
    # partial override must keep sliding from config
    assert merged2["calibration_overrides"]["clearance_mm"]["snug"] == 0.4
    assert merged2["calibration_overrides"]["clearance_mm"]["sliding"] == 0.35


def test_config_healing_backup_and_empty_env(tmp_path, monkeypatch):
    p = pths.save_config(pths.default_config())
    p.write_text("{ broken json")
    cfg = pths.load_config()  # heals to defaults
    assert cfg["slicer"]["presets"] == {}
    pths.save_config(cfg)
    backups = list(p.parent.glob("config.json.corrupt-*"))
    assert backups and backups[0].read_text() == "{ broken json"

    p.write_text(json.dumps({"printer": "oops", "calibration": [1, 2], "slicer": {"presets": {"machine": "M"}}}))
    healed = pths.load_config()
    assert isinstance(healed["printer"], dict)
    assert healed["slicer"]["presets"]["machine"] == "M"
    monkeypatch.setenv("THREEDPS_CONFIG_DIR", "")
    assert pths.config_dir() != Path(".")


def test_data_tables_immutable_and_guarded():
    mats = materials()
    mats["pla"]["density_g_cm3"] = 999
    assert materials()["pla"]["density_g_cm3"] == 1.24
    assert material_info(123) is None
    assert material_info("nylon")["name"].startswith("Nylon")


def test_calibration_validation_rules():
    cfg = pths.default_config()
    for kwargs in (
        {},
        {"clearance_kind": "snug"},
        {"measured_mm": 0.2},
        {"clearance_kind": "banana", "measured_mm": 0.2},
        {"clearance_kind": "snug", "measured_mm": -0.1},
        {"max_overhang_deg": 200},
        {"max_overhang_deg": float("nan")},
        {"flow_multiplier": 0},
        {"shrinkage_pct": -1},
    ):
        with pytest.raises(ValueError):
            record_calibration(cfg, **kwargs)
    ok = record_calibration(cfg, clearance_kind="snug", measured_mm=0.15)
    assert ok["calibration"]["clearance_mm"]["snug"] == 0.15


def test_coupon_estimate_is_heuristic_and_nonzero():
    est = estimate_coupon_material("pla", nozzle_mm=0.4, perimeters=3, infill_pct=15)
    assert est["total_g"] > 5.0
    assert est["support_g"] == 0.0
    assert "without supports" in est["note"]
    with pytest.raises(ValueError):
        generate_coupon(Path("/tmp/does-not-matter.xyz"))


# ---------------------------------------------------------------------------
# Helpers / mesh ops
# ---------------------------------------------------------------------------

def test_helper_validation_and_geometry():
    b = box(20, 20, 20)
    with pytest.raises(ValueError):
        box(-1, 2, 3)
    from threedps.helpers import tube

    with pytest.raises(ValueError):
        tube(6, 6, 20)
    # hole(z=..., no depth) no longer crashes and cuts from z upward
    h = hole(b, 4, 10, 10, z=15)
    assert h.is_valid
    assert h.volume == pytest.approx(8000 - math.pi * 4 * 5, rel=1e-2)
    with pytest.raises(ValueError):
        hole(b, 0, 10, 10)
    # tray lip is one solid, watertight
    with pytest.raises(ValueError):
        export_part(b, Path(os.environ["THREEDPS_CONFIG_DIR"]).parent / "x.stl", fmt="step")
    with pytest.raises(ValueError):
        bracket_plate(30, 20, 3.0, holes=[(100, 100)])
    lb = l_bracket(40, 30, 20, 3.0)
    base_vol = 40 * 20 * 3
    upright_vol = 3 * 20 * (30 - 2.4)
    overlap = 3 * 20 * 0.6
    holes_vol = 4 * math.pi * (3.4 / 2) ** 2 * 3
    assert lb.volume == pytest.approx(base_vol + upright_vol - overlap - holes_vol, rel=1e-2)


def test_tray_lip_is_watertight_single_body(tmp_path):
    t = tray(40, 30, 15, lip=1.0)
    stl = export_part(t, tmp_path / "tray_lip.stl")
    a = analyze_mesh(load_mesh(stl))
    assert a["watertight"] is True
    assert a["body_count"] == 1
    assert a["floating_components"] == 0


def test_mesh_ops_guardrails(fixtures, tmp_path):
    with pytest.raises(ValueError):
        transform_mesh(fixtures["cube"], tmp_path / "x.stl", scale=0)
    with pytest.raises(ValueError):
        transform_mesh(fixtures["cube"], tmp_path / "x.stl", scale=float("nan"))
    with pytest.raises(ValueError):
        transform_mesh(fixtures["cube"], tmp_path / "x.stl", rotate_xyz_deg=(0, 0, float("nan")))
    with pytest.raises(ValueError):
        transform_mesh(fixtures["cube"], fixtures["cube"])
    with pytest.raises(ValueError):
        transform_mesh(fixtures["cube"], tmp_path / "x.xyz")
    with pytest.raises(ValueError):
        transform_mesh(fixtures["overhang_t"], tmp_path / "o.stl", orient=99)
    # disjoint intersection is an error, not a crash
    far = tmp_path / "far.stl"
    cube2 = trimesh.creation.box(extents=(5, 5, 5))
    cube2.apply_translation([100, 100, 100])
    cube2.export(str(far))
    with pytest.raises(ValueError):
        boolean_mesh(fixtures["cube"], far, tmp_path / "empty.stl", op="intersection")


# ---------------------------------------------------------------------------
# Mesh accuracy fixes
# ---------------------------------------------------------------------------

def test_45_deg_wedge_passes_overhang_tolerance():
    from shapely.geometry import Polygon

    poly = Polygon([(0, 0), (10, 0), (0, 10)])
    mesh = trimesh.creation.extrude_polygon(poly, height=10)
    a = analyze_mesh(mesh, overhang_limit_deg=45)
    assert a["overhang"]["area_mm2"] == 0.0


def test_small_floating_gap_detected(fixtures):
    a = trimesh.creation.box(extents=(10, 10, 10))
    a.apply_translation([5, 5, 5])
    b = trimesh.creation.box(extents=(10, 10, 10))
    b.apply_translation([20, 5, 15.2 + 5])  # min z = 10.2 => 0.2 above bed
    m = trimesh.util.concatenate([a, b])
    info = analyze_mesh(m)
    assert info["body_count"] == 2
    assert info["floating_components"] == 1


def test_hollow_part_cavity_not_floating():
    outer = trimesh.creation.box(extents=(20, 20, 20))
    outer.apply_translation([10, 10, 10])
    inner = trimesh.creation.box(extents=(10, 10, 10))
    inner.apply_translation([10, 10, 10])
    inner.invert()
    hollow = trimesh.util.concatenate([outer, inner])
    info = analyze_mesh(hollow)
    assert info["watertight"] is True
    assert info["body_count"] == 1
    assert info["cavities"] == 1
    assert info["floating_components"] == 0


def test_exact_bed_size_fits_and_obj_seams_merge(tmp_path):
    bed = trimesh.creation.box(extents=(220, 220, 20))
    bed.apply_translation([110, 110, 10])
    assert analyze_mesh(bed, bed_mm=[220, 220, 250])["fits_bed_current"] is True

    pts = [(0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0), (0, 0, 20), (20, 0, 20), (20, 20, 20), (0, 20, 20)]
    faces = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    v, vt, vn, f = [], [], [], []
    vi = ti = 1
    for tri in faces:
        for pidx in tri:
            x, y, z = pts[pidx]
            v.append(f"v {x} {y} {z}")
        for _ in range(3):
            vt.append(f"vt 0.{ti} 0.2")
            vn.append("vn 0 0 1")
        f.append(f"f {vi}/{ti}/{ti} {vi+1}/{ti+1}/{ti+1} {vi+2}/{ti+2}/{ti+2}")
        vi += 3
        ti += 3
    obj = tmp_path / "seams.obj"
    obj.write_text("\n".join(v + vt + vn + f) + "\n")
    info = analyze_mesh(load_mesh(obj))
    assert info["watertight"] is True
    assert info["body_count"] == 1


def test_3mf_inch_units_scaled(tmp_path):
    import zipfile

    cube = trimesh.creation.box(extents=(1, 1, 1))
    p = tmp_path / "inch.3mf"
    cube.export(str(p))
    with zipfile.ZipFile(p) as zf:
        names = zf.namelist()
        model_name = next(n for n in names if n.lower().endswith(".model"))
        contents = {n: zf.read(n) for n in names}
    text = contents[model_name].decode("utf-8")
    assert "unit=" in text
    import re

    text = re.sub(r'unit="[^"]+"', 'unit="inch"', text)
    contents[model_name] = text.encode("utf-8")
    with zipfile.ZipFile(p, "w") as zf:
        for n, data in contents.items():
            zf.writestr(n, data)
    m = load_mesh(p)
    assert max(m.extents) == pytest.approx(25.4, rel=1e-2)


def test_thin_wall_area_weighting_and_failure_warning():
    # big thin wall next to a dense cluster of small thick faces must still be flagged
    outer = trimesh.creation.box(extents=(40, 0.3, 20))
    outer.apply_translation([20, 0.15, 10])
    cyl = trimesh.creation.cylinder(radius=3, height=20, sections=128)
    cyl.apply_translation([20, 10, 10])
    mesh = trimesh.boolean.union([outer, cyl], engine="manifold")
    a = analyze_mesh(mesh, min_wall_mm=1.2, nozzle_mm=0.4)
    thin = a["thin_walls"]
    assert thin["min_mm"] == pytest.approx(0.3, abs=0.1)
    assert max(thin["thin_fraction"], thin["thin_area_fraction"]) > 0.02

    # injected thin-wall failure must not look like a clean pass
    metrics = analyze_mesh(trimesh.creation.box(extents=(20, 20, 20)))
    metrics["thin_walls"] = {"method": "ray_cast_inward_failed", "samples": 0, "min_mm": None, "thin_fraction": 0}
    brief = normalize_brief({"use_case": "household", "material": "pla"})
    r = evaluate(brief, metrics)
    ids = {f["id"] for f in r["findings"]}
    assert "WALL-003" in ids
    assert r["verdict"] == TIER_CAUTION


# ---------------------------------------------------------------------------
# Rules: budgets / coupon / printlint errors
# ---------------------------------------------------------------------------

def _clean_metrics():
    m = trimesh.creation.box(extents=(20, 20, 20))
    m.apply_translation([10, 10, 10])
    return analyze_mesh(m)


def test_sliced_job_budget_counts_quantity_and_coupon():
    metrics = _clean_metrics()
    sliced = {"total_g": 4.0, "time_min": 10.0, "supports_enabled": False}
    brief = normalize_brief({"use_case": "household", "material": "pla", "quantity": 3, "max_material_g": 10.0})
    r = evaluate(brief, metrics, slice_result={"backend": "x", "failed": False, "warnings": [], **sliced})
    assert r["verdict"] == TIER_FAIL
    assert any(f["id"] == "BUD-001" and f["severity"] == "error" for f in r["findings"])
    b2 = normalize_brief({"use_case": "household", "material": "pla", "quantity": 3, "max_material_g": 12.5})
    r2 = evaluate(b2, metrics, slice_result={"backend": "x", "failed": False, "warnings": [], **sliced})
    assert r2["verdict"] == TIER_READY
    assert r2["material_report"]["sliced"]["job_total_g"] == 12.0
    # coupon is included too
    b3 = normalize_brief(
        {"use_case": "household", "material": "pla", "quantity": 3, "coupon_requested": True, "max_material_g": 12.5}
    )
    r3 = evaluate(b3, metrics, slice_result={"backend": "x", "failed": False, "warnings": [], **sliced})
    assert r3["verdict"] == TIER_FAIL
    assert r3["material_report"]["estimated"]["coupon_g"] > 0


def test_sliced_missing_totals_and_unverified_cost_cap_verdict():
    metrics = _clean_metrics()
    brief = normalize_brief({"use_case": "household", "material": "pla", "max_material_g": 50})
    r = evaluate(brief, metrics, slice_result={"backend": "x", "failed": False, "warnings": [], "total_g": None, "time_min": None})
    assert r["verdict"] == TIER_CAUTION
    ids = {f["id"] for f in r["findings"]}
    assert "SLICE-003" in ids and "BUD-001" in ids

    b2 = normalize_brief({"use_case": "household", "material": "pla", "max_cost": 1.0})
    r2 = evaluate(b2, metrics)
    assert r2["verdict"] == TIER_CAUTION
    ids2 = {f["id"]: f for f in r2["findings"]}
    assert ids2["BUD-003"]["severity"] == "warning"
    b3 = normalize_brief(
        {"use_case": "household", "material": "pla", "max_cost": 0.01, "material_cost_per_g": 0.05}
    )
    r3 = evaluate(b3, metrics)
    assert any(f["id"] == "BUD-004" for f in r3["findings"])


def test_printlint_error_is_not_clean():
    metrics = _clean_metrics()
    brief = normalize_brief({"use_case": "household", "material": "pla"})
    r = evaluate(
        brief,
        metrics,
        lint_result={"available": True, "error": "boom", "failed_findings": []},
    )
    ids = {f["id"] for f in r["findings"]}
    assert "LINT-ERR" in ids
    assert r["lint"]["error"] == "boom"
    assert r["verdict"] == TIER_CAUTION


def test_uncalibrated_fit_measured_warns():
    metrics = _clean_metrics()
    brief = normalize_brief(
        {"use_case": "household", "material": "pla", "clearances": [{"name": "lid", "kind": "snug", "measured_mm": 0.1}]}
    )
    r = evaluate(brief, metrics)
    assert r["verdict"] == TIER_CAUTION
    assert any(f["id"].startswith("FIT-") and "not calibrated" in f["message"] for f in r["findings"])


def test_unavailable_slice_is_ignored_static():
    metrics = _clean_metrics()
    brief = normalize_brief({"use_case": "household", "material": "pla"})
    r = evaluate(brief, metrics, slice_result={"available": False, "failed": False, "error": "no"})
    assert r["verdict"] == TIER_PASS


def test_savings_tip_never_below_infill_floor():
    metrics = _clean_metrics()
    brief = normalize_brief({"use_case": "dirty", "material": "petg", "efficiency_priority": "material"})
    r = evaluate(brief, metrics)
    tips = " ".join(r["material_report"]["savings_tips"])
    assert "Lowering infill" not in tips


# ---------------------------------------------------------------------------
# CLI behaviour
# ---------------------------------------------------------------------------

def test_cli_errors_exit_2_without_side_effects(fixtures, tmp_path, capsys):
    rc = main(["verify", str(fixtures["cube"]), "--use-case", "banana", "--out", str(tmp_path / "bad")])
    assert rc == 2
    assert not (tmp_path / "bad").exists()
    capsys.readouterr()
    missing = tmp_path / "nope.stl"
    rc2 = main(["verify", str(missing)])
    assert rc2 == 2
    assert not (tmp_path / "3dps-output").exists()
    capsys.readouterr()
    f = tmp_path / "afile"
    f.write_text("x")
    rc3 = main(["verify", str(fixtures["cube"]), "--out", str(f)])
    assert rc3 == 2
    capsys.readouterr()
    rc4 = main(["verify", str(fixtures["cube"]), "--timeout", "0"])
    assert rc4 == 2
    capsys.readouterr()
    rc5 = main(["mesh", "transform", str(fixtures["cube"]), "-o", str(tmp_path / "o.stl"), "--rotate", "a,b,c"])
    assert rc5 == 2
    capsys.readouterr()
    rc6 = main(["coupon", "--out", str(tmp_path)])
    assert rc6 == 2
    capsys.readouterr()
    rc7 = main(["calibrate", "record", "--flow-multiplier", "-1"])
    assert rc7 == 2
    capsys.readouterr()


def test_cli_saved_brief_discovery_and_printer_override(fixtures, tmp_path, capsys):
    out = tmp_path / "food.verify"
    out.mkdir()
    (out / "brief.json").write_text(json.dumps({"name": "cube", "use_case": "food-contact", "material": "petg"}))
    rc = main(["verify", str(fixtures["cube"]), "--out", str(out), "--no-slice", "--no-preview", "--json"])
    assert rc == 1
    report = json.loads(capsys.readouterr().out)
    assert report["brief"]["use_case"] == "food-contact"
    assert report["safety_gate"] is True
    assert report["verdict"].startswith("CAUTION")
    # printer override must apply with an explicit brief too
    bpath = tmp_path / "brief.json"
    bpath.write_text(json.dumps({"name": "cube", "use_case": "household", "material": "pla", "printer": "Orig"}))
    rc2 = main([
        "verify", str(fixtures["cube"]), "--brief", str(bpath), "--printer", "Override", "--out",
        str(tmp_path / "ov"), "--no-slice", "--no-preview", "--json",
    ])
    report2 = json.loads(capsys.readouterr().out)
    assert report2["brief"]["printer"] == "Override"


def test_cli_init_job_protection_slug_and_efficiency(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    rc = main(["init-job", "../../evil"])
    assert rc == 2
    assert not (tmp_path.parent / "evil").exists()
    capsys.readouterr()
    rc2 = main(["init-job", "holder", "--use-case", "dirty", "--material", "petg", "--json"])
    assert rc2 == 0
    capsys.readouterr()
    job = tmp_path / "print-jobs" / "holder"
    brief = json.loads((job / "brief.json").read_text())
    assert brief["efficiency_priority"] == "strength_per_gram"
    (job / "part.py").write_text("# edited by user\n")
    (job / "brief.json").write_text(json.dumps({"name": "keepme"}))
    rc3 = main(["init-job", "holder", "--use-case", "dirty"])
    assert rc3 == 2
    assert json.loads((job / "brief.json").read_text())["name"] == "keepme"
    capsys.readouterr()
    rc4 = main(["init-job", "holder", "--use-case", "dirty", "--force"])
    assert rc4 == 0
    assert (job / "part.py").read_text() == "# edited by user\n"
    assert json.loads((job / "brief.json").read_text())["use_case"] == "dirty-workshop"
    assert not list(tmp_path.glob("print-jobs/evil*"))


# ---------------------------------------------------------------------------
# Slicer/profile logic without external slicers
# ---------------------------------------------------------------------------

def _write_profile(root: Path, subdir: str, filename: str, data: dict):
    d = root / subdir
    d.mkdir(parents=True, exist_ok=True)
    (d / filename).write_text(json.dumps(data))


@pytest.fixture
def fake_profile_root(tmp_path):
    root = tmp_path / "profiles" / "FAKE"
    _write_profile(
        root, "machine", "Vendor A 0.4 nozzle.json",
        {
            "type": "machine", "name": "Vendor A 0.4 nozzle", "printer_model": "Vendor A",
            "printable_area": ["0x0", "120x0", "120x100", "0x100"], "printable_height": "90",
            "instantiation": "true",
        },
    )
    _write_profile(
        root, "machine", "Vendor B 0.6 nozzle.json",
        {
            "type": "machine", "name": "Vendor B 0.6 nozzle", "printer_model": "Vendor B",
            "printable_area": ["0x0", "200x0", "200x200", "0x200"], "printable_height": "200",
            "instantiation": "true",
        },
    )
    _write_profile(
        root, "process", "0.20mm Standard @Vendor A.json",
        {
            "type": "process", "name": "0.20mm Standard @Vendor A", "layer_height": "0.2",
            "wall_loops": "2", "sparse_infill_density": "15%", "enable_support": "0",
            "compatible_printers": ["Vendor A 0.4 nozzle"], "instantiation": "true",
        },
    )
    _write_profile(
        root, "process", "0.28mm Standard @Vendor B.json",
        {
            "type": "process", "name": "0.28mm Standard @Vendor B", "layer_height": "0.28",
            "wall_loops": "2", "sparse_infill_density": "15%", "enable_support": "0",
            "compatible_printers": ["Vendor B 0.6 nozzle"], "instantiation": "true",
        },
    )
    _write_profile(
        root, "filament", "Vendor PLA.json",
        {
            "type": "filament", "name": "Vendor PLA", "filament_type": ["PLA"],
            "filament_density": ["1.24"], "compatible_printers": ["Vendor A 0.4 nozzle"], "instantiation": "true",
        },
    )
    _write_profile(
        root, "filament", "Vendor PETG.json",
        {
            "type": "filament", "name": "Vendor PETG", "filament_type": ["PETG"],
            "filament_density": ["1.27"], "compatible_printers": ["Vendor A 0.4 nozzle"], "instantiation": "true",
        },
    )
    _write_profile(
        root, "filament", "Support for PA.json",
        {
            "type": "filament", "name": "Support for PA", "filament_type": ["SUPPORT"],
            "filament_density": ["1.0"], "compatible_printers": ["Vendor A 0.4 nozzle"], "instantiation": "true",
        },
    )
    _write_profile(
        root, "filament", "Vendor PA.json",
        {
            "type": "filament", "name": "Vendor PA", "filament_type": ["PA"],
            "filament_density": ["1.14"], "compatible_printers": ["Vendor A 0.4 nozzle"], "instantiation": "true",
        },
    )
    _write_profile(
        root, "filament", "Vendor PCTG.json",
        {
            "type": "filament", "name": "Vendor PCTG", "filament_type": ["PCTG"],
            "filament_density": ["1.23"], "compatible_printers": ["Vendor A 0.4 nozzle"], "instantiation": "true",
        },
    )
    return tmp_path / "profiles"


def test_profile_selection_and_validation(fake_profile_root):
    idx = ProfileIndex([fake_profile_root])
    machine = select_machine(idx, "Vendor A", 0.4, strict=True)
    assert machine == "Vendor A 0.4 nozzle"
    with pytest.raises(SlicerError):
        select_machine(idx, "Vendor X", 0.4, strict=True)
    with pytest.raises(SlicerError):
        select_machine(idx, "Vendor A", 0.5, strict=True)
    process = select_process(idx, layer_height_mm=0.2, nozzle_mm=0.4, machine_name=machine)
    assert process == "0.20mm Standard @Vendor A"
    fil = select_filament(idx, "pa", machine)
    assert fil == "Vendor PA"
    with pytest.raises(SlicerError):
        select_filament(idx, "pc", machine)
    presets = {"machine": machine, "process": process, "filament": "Vendor PLA"}
    assert validate_json_presets(idx, presets, material_key="pla", printer_name="Vendor A", nozzle_mm=0.4) == []
    bad = {**presets, "process": "0.28mm Standard @Vendor B"}
    assert validate_json_presets(idx, bad, material_key="pla", printer_name="Vendor A", nozzle_mm=0.4)
    bad2 = {**presets, "filament": "Support for PA"}
    assert validate_json_presets(idx, bad2, material_key="pa", printer_name="Vendor A", nozzle_mm=0.4)


def _make_fake_slicer_binary(tmp_path: Path, script_body: str) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    p = tmp_path / "fake_slicer.py"
    p.write_text("#!/usr/bin/env python3\n" + script_body)
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return p


def test_stale_slice_outputs_cannot_satisfy_new_slice(fake_profile_root, fixtures, tmp_path, monkeypatch):
    import threedps.slicers as S

    fake_bin = _make_fake_slicer_binary(tmp_path, "import sys\nsys.exit(0)\n")
    monkeypatch.setattr(
        S, "detect_slicers",
        lambda: [{"backend": "bambu-studio", "name": "Fake", "path": str(fake_bin), "version": "0", "profile_roots": [str(fake_profile_root)]}],
    )
    out = tmp_path / "out"
    out.mkdir()
    (out / "plate_1.gcode").write_text("; total filament weight [g] : 99.00\n")
    (out / "ready.3mf").write_text("stale")
    (out / "result.json").write_text(json.dumps({"return_code": 0, "error_string": "Success.", "sliced_plates": [{"warning_message": ""}]}))
    cfg = {
        "slicer": {
            "backend": "bambu-studio",
            "presets": {"machine": "Vendor A 0.4 nozzle", "process": "0.20mm Standard @Vendor A", "filament": "Vendor PLA"},
        }
    }
    res = S.slice_model(fixtures["cube"], out, config=cfg, material_key="pla", printer_name="Vendor A", nozzle_mm=0.4, layer_height_mm=0.2)
    assert res["available"] is True
    assert res["failed"] is True
    assert "without producing G-code" in res["error"]
    assert res["total_g"] is None
    assert res["artifact_gcode"] is None
    assert not (out / "plate_1.gcode").exists()
    assert not (out / "ready.3mf").exists()


def test_fake_slicer_readback_supports_and_effective_settings(fake_profile_root, fixtures, tmp_path, monkeypatch):
    import threedps.slicers as S

    script = r'''
import json, sys
from pathlib import Path
args = sys.argv[1:]
outdir = Path(args[args.index("--outputdir") + 1])
outdir.mkdir(parents=True, exist_ok=True)
# read process json to echo selected settings
proc_path = args[args.index("--load-settings") + 1].split(";")[1]
proc = json.loads(Path(proc_path).read_text())
(outdir / "plate_1.gcode").write_text(
    "; total estimated time: 5m 0s\n"
    "; total filament length [mm] : 1000\n"
    "; total filament weight [g] : 3.50\n"
    f"; enable_support = {proc.get('enable_support')}\n"
    f"; wall_loops = {proc.get('wall_loops')}\n"
    f"; sparse_infill_density = {proc.get('sparse_infill_density')}\n"
    f"; layer_height = {proc.get('layer_height')}\n"
    f"; curr_bed_type = {proc.get('curr_bed_type')}\n"
)
(outdir / "result.json").write_text(json.dumps({"return_code": 0, "error_string": "Success.", "sliced_plates": [{"warning_message": ""}]}))
(outdir / "ready.3mf").write_text("fake")
'''
    fake_bin = _make_fake_slicer_binary(tmp_path, script)
    monkeypatch.setattr(
        S, "detect_slicers",
        lambda: [{"backend": "bambu-studio", "name": "Fake", "path": str(fake_bin), "version": "0", "profile_roots": [str(fake_profile_root)]}],
    )
    cfg = {
        "slicer": {
            "backend": "bambu-studio",
            "presets": {"machine": "Vendor A 0.4 nozzle", "process": "0.20mm Standard @Vendor A", "filament": "Vendor PLA"},
            "bed_type": "Textured PEI Plate",
        }
    }
    out = tmp_path / "out"
    res = S.slice_model(
        fixtures["cube"], out, config=cfg, material_key="pla", printer_name="Vendor A",
        nozzle_mm=0.4, layer_height_mm=0.2, supports_enabled=False, perimeters=3, infill_pct=20,
    )
    assert res["available"] and not res["failed"], res
    assert res["total_g"] == 3.5 and res["time_min"] == 5.0
    assert res["effective_settings"]["enable_support"] == "0"
    assert res["effective_settings"]["curr_bed_type"] == "Textured PEI Plate"
    assert res["profiles_used"]["machine"] == "Vendor A 0.4 nozzle"
    assert Path(res["artifact_gcode"]).exists()

    # Now a malicious/misconfigured slice that ignores "supports off": must fail.
    script_bad = script.replace("proc.get('enable_support')", "'1'")
    p = tmp_path / "bad_slicer.py"
    p.write_text("#!/usr/bin/env python3\n" + script_bad)
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(
        S, "detect_slicers",
        lambda: [{"backend": "bambu-studio", "name": "Fake", "path": str(p), "version": "0", "profile_roots": [str(fake_profile_root)]}],
    )
    out2 = tmp_path / "out2"
    res2 = S.slice_model(
        fixtures["cube"], out2, config=cfg, material_key="pla", printer_name="Vendor A",
        nozzle_mm=0.4, layer_height_mm=0.2, supports_enabled=False,
    )
    assert res2["failed"] is True
    assert "support" in (res2["error"] or "").lower()


def test_slice_model_unknown_backend_is_unavailable_not_fail(fixtures, tmp_path):
    import threedps.slicers as S

    res = S.slice_model(fixtures["cube"], tmp_path / "o", backend="banana")
    assert res["available"] is False
    assert res["failed"] is False
    assert "Unknown slicer" in res["error"]


def test_prusa_adapter_settings_readback_and_stale_guard(tmp_path, monkeypatch):
    import threedps.slicers as S
    from pathlib import Path

    machine = tmp_path / "machine.ini"
    process = tmp_path / "process.ini"
    filament = tmp_path / "PETG.ini"
    for p in (machine, process, filament):
        p.write_text("; preset\n")
    fake_bin = str(tmp_path / "prusa-slicer")

    def fake_run(cmd, capture_output=True, text=True, timeout=180):
        out_idx = cmd.index("--output") + 1
        out = Path(cmd[out_idx])
        out.write_text(
            "\n".join(["; " + "x" * 20 for _ in range(200)])
            + "\n; filament used [g] = 12.34\n"
            + "; estimated printing time (normal mode) = 1h 2m 3s\n"
            + "; support_material = 0\n"
            + "; perimeters = 4\n"
            + "; fill_density = 25%\n"
            + "; layer_height = 0.2\n"
        )
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(S.subprocess, "run", fake_run)
    out = tmp_path / "out"
    res = S._slice_prusa(
        fake_bin, tmp_path / "cube.stl", out,
        {"machine": str(machine), "process": str(process), "filament": str(filament)},
        supports_enabled=False,
        overrides={"wall_loops": "4", "sparse_infill_density": "25%", "layer_height": "0.2"},
        layer_height_mm=0.2,
    )
    assert res["failed"] is False
    assert res["total_g"] == 12.34
    assert res["time_min"] == pytest.approx(62.05, abs=0.1)
    assert res["effective_settings"]["support_material"] == "0"

    # preset that enables supports despite consent => failed
    def fake_run_supports(cmd, capture_output=True, text=True, timeout=180):
        out = Path(cmd[cmd.index("--output") + 1])
        out.write_text("; filament used [g] = 1\n; support_material = 1\n; perimeters = 4\n; fill_density = 25%\n; layer_height = 0.2\n")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(S.subprocess, "run", fake_run_supports)
    res2 = S._slice_prusa(
        fake_bin, tmp_path / "cube.stl", tmp_path / "out2",
        {"machine": str(machine), "process": str(process), "filament": str(filament)},
        supports_enabled=False,
        overrides={"wall_loops": "4", "sparse_infill_density": "25%", "layer_height": "0.2"},
        layer_height_mm=0.2,
    )
    assert res2["failed"] is True
    assert "support" in res2["error"].lower()


def test_prusa_missing_presets_raise_and_configure_requires_files(fixtures, tmp_path, monkeypatch):
    import threedps.slicers as S
    import threedps.setup_logic as SL

    with pytest.raises(SlicerError):
        S._slice_prusa(str(tmp_path / "missing-bin"), fixtures["cube"], tmp_path / "o", {}, supports_enabled=False)

    monkeypatch.setattr(
        SL, "detect_slicers",
        lambda: [{"backend": "prusaslicer", "name": "PrusaSlicer", "path": str(tmp_path / "missing-bin"), "version": None, "profile_roots": []}],
    )
    with pytest.raises(SlicerError):
        SL.configure(backend="prusaslicer", machine_preset="/no/such.ini", process_preset="/no/such.ini", filament_preset="/no/such.ini", save=False)
    m = tmp_path / "m.ini"; pr = tmp_path / "p.ini"; fi = tmp_path / "f.ini"
    for p in (m, pr, fi):
        p.write_text("x")
    res = SL.configure(
        backend="prusaslicer", printer_name="My Prusa", nozzle_mm=0.6, layer_height_mm=0.3,
        machine_preset=str(m), process_preset=str(pr), filament_preset=str(fi),
    )
    assert res["printer"]["name"] == "My Prusa"
    assert res["printer"]["nozzle_mm"] == 0.6


def test_configure_validation_rejects_bad_inputs(fake_profile_root, monkeypatch):
    import threedps.setup_logic as SL

    monkeypatch.setattr(
        SL, "detect_slicers",
        lambda: [{"backend": "bambu-studio", "name": "Fake", "path": "/bin/true", "version": "0", "profile_roots": [str(fake_profile_root)]}],
    )
    with pytest.raises(SlicerError):
        SL.configure(nozzle_mm=-1)
    with pytest.raises(SlicerError):
        SL.configure(nozzle_mm=0.4, layer_height_mm=0.5)
    with pytest.raises(SlicerError):
        SL.configure(material="unobtanium")
    with pytest.raises(SlicerError):
        SL.configure(printer_name="Nonexistent Printer")
    res = SL.configure(printer_name="Vendor A", material="nylon", save=False)
    assert res["material"] == "pa"
    assert res["presets"]["machine"] == "Vendor A 0.4 nozzle"
    assert res["printer"]["bed_mm"] == [120.0, 100.0, 90.0]


def test_reconfigure_keeps_custom_bed_type(fake_profile_root, monkeypatch):
    import threedps.setup_logic as SL

    monkeypatch.setattr(
        SL, "detect_slicers",
        lambda: [{"backend": "bambu-studio", "name": "Fake", "path": "/bin/true", "version": "0", "profile_roots": [str(fake_profile_root)]}],
    )
    SL.configure(printer_name="Vendor A", material="pla", bed_type="Cool Plate")
    assert SL.configure(printer_name="Vendor A", material="petg")["bed_type"] == "Cool Plate"


def test_linux_detection_appimage_and_flatpak(monkeypatch, tmp_path):
    import threedps.slicers as S

    monkeypatch.setattr(S, "_candidate_dirs", lambda backend: [])
    monkeypatch.setattr(S, "_linux_binary_candidates", lambda backend: [])

    home = tmp_path / "home"
    apps = home / "Applications"
    apps.mkdir(parents=True)
    appimage = apps / "OrcaSlicer_Linux_2.3.0.AppImage"
    appimage.write_text("#!/bin/sh\n")
    appimage.chmod(appimage.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(S.shutil, "which", lambda name: None)
    found = {d["backend"]: d for d in S.detect_slicers()}
    assert "orcaslicer" in found
    assert found["orcaslicer"]["path"] == str(appimage)
    assert "command_prefix" not in found["orcaslicer"]

    # Flatpak installs (OrcaSlicer is commonly installed as a Flatpak on Linux)
    flatpak_bin = tmp_path / "flatpak"
    flatpak_bin.write_text("#!/bin/sh\n")
    flatpak_bin.chmod(flatpak_bin.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(S, "_appimage_candidates", lambda backend: [])
    monkeypatch.setattr(S.shutil, "which", lambda name: str(flatpak_bin) if name == "flatpak" else None)
    monkeypatch.setattr(
        S.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(
            returncode=0,
            stdout="com.prusa3d.PrusaSlicer\nio.github.softfever.OrcaSlicer\n",
            stderr="",
        ),
    )
    found2 = S.detect_slicers()
    backend_order = [d["backend"] for d in found2]
    assert backend_order.index("orcaslicer") < backend_order.index("prusaslicer")
    orca = next(d for d in found2 if d["backend"] == "orcaslicer")
    assert orca["path"] == str(flatpak_bin)
    assert orca["command_prefix"] == ["run", "io.github.softfever.OrcaSlicer"]
    assert orca["launch"].endswith("flatpak run io.github.softfever.OrcaSlicer")


def test_get_slicer_auto_prefers_orca_and_honours_configured_backend(monkeypatch, fake_profile_root):
    import threedps.slicers as S

    detected = [
        {"backend": "orcaslicer", "name": "OrcaSlicer", "path": "/bin/true", "version": None, "profile_roots": [str(fake_profile_root)], "command_prefix": ["run", "io.github.softfever.OrcaSlicer"]},
        {"backend": "prusaslicer", "name": "PrusaSlicer", "path": "/bin/true", "version": None, "profile_roots": []},
    ]
    monkeypatch.setattr(S, "detect_slicers", lambda: detected)
    auto = S.get_slicer("auto", {"slicer": {"backend": None}})
    assert auto["backend"] == "orcaslicer"
    assert auto["command_prefix"] == ["run", "io.github.softfever.OrcaSlicer"]
    configured = S.get_slicer("auto", {"slicer": {"backend": "prusaslicer"}})
    assert configured["backend"] == "prusaslicer"
    explicit = S.get_slicer("orcaslicer", {"slicer": {"backend": "prusaslicer"}})
    assert explicit["backend"] == "orcaslicer"


def test_slice_model_backend_source_and_command_prefix(fake_profile_root, fixtures, tmp_path, monkeypatch):
    import threedps.slicers as S

    script = r'''
import json, sys
from pathlib import Path
args = sys.argv[1:]
outdir = Path(args[args.index("--outputdir") + 1])
outdir.mkdir(parents=True, exist_ok=True)
(outdir / "plate_1.gcode").write_text(
    "; estimated printing time (normal mode) = 1m 0s\n"
    "; total filament weight [g] : 2.00\n"
    "; enable_support = 0\n; wall_loops = 2\n; sparse_infill_density = 15%\n; layer_height = 0.2\n"
)
(outdir / "result.json").write_text(json.dumps({"return_code": 0, "error_string": "Success.", "sliced_plates": [{"warning_message": ""}]}))
(outdir / "ready.3mf").write_text("fake")
'''
    fake_flatpak = _make_fake_slicer_binary(tmp_path / "flatpak_test", script)
    # Use the fake binary as the 'flatpak' executable; command_prefix simulates `flatpak run <id>`.
    monkeypatch.setattr(
        S, "detect_slicers",
        lambda: [{
            "backend": "orcaslicer", "name": "OrcaSlicer", "path": str(fake_flatpak), "version": "0",
            "profile_roots": [str(fake_profile_root)], "command_prefix": ["run", "io.github.softfever.OrcaSlicer"],
        }],
    )
    cfg_auto = {"slicer": {"backend": None, "presets": {}}}
    res = S.slice_model(
        fixtures["cube"], tmp_path / "o1", config=cfg_auto, material_key="pla", printer_name="Vendor A",
        nozzle_mm=0.4, layer_height_mm=0.2,
    )
    assert res["available"] is True and res["failed"] is False, res
    assert res["backend"] == "orcaslicer"
    assert res["backend_source"] == "auto-detected"
    cfg_pinned = {"slicer": {"backend": "orcaslicer", "path": str(fake_flatpak), "presets": {
        "machine": "Vendor A 0.4 nozzle", "process": "0.20mm Standard @Vendor A", "filament": "Vendor PLA"}}}
    res2 = S.slice_model(
        fixtures["cube"], tmp_path / "o2", config=cfg_pinned, material_key="pla", printer_name="Vendor A",
        nozzle_mm=0.4, layer_height_mm=0.2,
    )
    assert res2["failed"] is False
    assert res2["backend_source"] == "config"


def test_setup_script_paths_empty_env(monkeypatch, tmp_path):
    import importlib.util

    script = Path(__file__).resolve().parents[1] / "skills/setup-3d-printing/scripts/setup.py"
    spec = importlib.util.spec_from_file_location("setup_script", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setenv("THREEDPS_CONFIG_DIR", "")
    monkeypatch.setenv("THREEDPS_DATA_DIR", "")
    monkeypatch.setenv("THREEDPS_VENV", "")
    config_dir, data_dir, venv_dir = mod._paths()
    assert config_dir == Path.home() / ".config" / "3d-printing-skills"
    assert data_dir == Path.home() / ".local" / "share" / "3d-printing-skills"
    assert venv_dir == data_dir / "venv"


# ---------------------------------------------------------------------------
# Minimum-material lightweighting (Voronoi / hexagon / circle / square)
# ---------------------------------------------------------------------------

def _solid_block(tmp_path, name="block.stl", size=(40, 40, 10)):
    m = trimesh.creation.box(extents=size)
    m.apply_translation([size[0] / 2, size[1] / 2, size[2] / 2])
    p = tmp_path / name
    m.export(str(p))
    return p


@pytest.mark.parametrize("shape", ["organic", "hexagon", "circle", "square"])
def test_lighten_shapes_symmetric_and_sturdy(tmp_path, shape):
    from threedps.lightweight import voronoi_lighten

    base = _solid_block(tmp_path)
    out = tmp_path / f"light_{shape}.stl"
    info = voronoi_lighten(
        base, out, shape=shape, target_reduction=0.20, max_reduction=0.30,
        strut_mm=3.0, margin_mm=3.0, cell_mm=12.0, allow_no_saving=True,
    )
    assert info["cutout_shape"] == shape
    assert info["symmetry_axes"] == ["x", "y"]
    assert info["watertight"] is True
    assert info["cutouts_applied"] > 0
    assert 0.05 < info["removed_fraction"] <= 0.30 + 1e-6
    assert info["lightened_volume_mm3"] < info["baseline_volume_mm3"]
    m = load_mesh(out)
    assert m.is_watertight and m.is_volume
    cs = info["cutout_centroids"]
    assert cs

    def has(x, y):
        return any(abs(c["u"] - x) <= 0.6 and abs(c["v"] - y) <= 0.6 for c in cs)

    for c in cs:
        assert has(40.0 - c["u"], c["v"]), f"{shape} not left-right symmetric at {c}"
        assert has(c["u"], 40.0 - c["v"]), f"{shape} not top-bottom symmetric at {c}"


def test_lighten_hexagonal_alias_and_parameters(tmp_path):
    from threedps.lightweight import voronoi_lighten

    base = _solid_block(tmp_path)
    info = voronoi_lighten(base, tmp_path / "hex.stl", shape="hexagonal", strut_mm=3, margin_mm=3, cell_mm=12)
    assert info["cutout_shape"] == "hexagon"
    info2 = voronoi_lighten(base, tmp_path / "none.stl", symmetry="none", strut_mm=3, margin_mm=3, cell_mm=12)
    assert info2["symmetry_axes"] == []
    with pytest.raises(ValueError):
        voronoi_lighten(base, tmp_path / "x.stl", target_reduction=0.4, max_reduction=0.3)
    with pytest.raises(ValueError):
        voronoi_lighten(base, tmp_path / "x.stl", max_reduction=0.9)
    with pytest.raises(ValueError):
        voronoi_lighten(base, base)
    with pytest.raises(ValueError):
        voronoi_lighten(base, tmp_path / "x.stl", shape="star")


def test_lighten_no_safe_region_and_asymmetric(tmp_path):
    from threedps.lightweight import voronoi_lighten

    thin = trimesh.creation.box(extents=(4, 20, 10))
    thin.apply_translation([2, 10, 5])
    thin_p = tmp_path / "thin.stl"
    thin.export(str(thin_p))
    info = voronoi_lighten(thin_p, tmp_path / "thin_out.stl", margin_mm=3.0, strut_mm=2.4, cell_mm=12)
    assert info["cutouts_applied"] == 0
    assert info["removed_fraction"] == 0.0
    assert "No safe cut-out region" in info["reason"]

    a = trimesh.creation.box(extents=(40, 10, 10)); a.apply_translation([20, 5, 5])
    b = trimesh.creation.box(extents=(10, 40, 10)); b.apply_translation([5, 20, 5])
    lshape = trimesh.boolean.union([a, b], engine="manifold")
    lp = tmp_path / "l.stl"
    lshape.export(str(lp))
    info2 = voronoi_lighten(lp, tmp_path / "l_out.stl", shape="circle", margin_mm=2.0, strut_mm=2.4, cell_mm=10, target_reduction=0.15, max_reduction=0.25)
    assert info2["watertight"] is True


def test_brief_minimize_material_and_cutout_shape():
    b = normalize_brief({"use_case": "household", "minimize_material": "yes", "cutout_shape": "Hexagonal"})
    assert b["minimize_material"] is True
    assert b["cutout_shape"] == "hexagon"
    assert normalize_brief({"cutout_shape": "voronoi"})["cutout_shape"] == "organic"
    assert normalize_brief({})["minimize_material"] is False
    assert normalize_brief({})["cutout_shape"] == "organic"
    with pytest.raises(BriefError):
        normalize_brief({"cutout_shape": "star"})
    with pytest.raises(BriefError):
        normalize_brief({"minimize_material": "maybe"})


def test_minimize_material_rules_tips_and_report_fields():
    from threedps.rules import evaluate

    metrics = _clean_metrics()
    for use_case, shape in (("household", "circle"), ("dirty-workshop", "organic")):
        brief = normalize_brief({"use_case": use_case, "material": "petg", "minimize_material": True, "cutout_shape": shape})
        r = evaluate(brief, metrics)
        assert r["material_report"]["minimize_material"] is True
        assert r["material_report"]["cutout_shape"] == shape
        tips = " ".join(r["material_report"]["savings_tips"])
        assert "3dps lighten" in tips and f"--shape {shape}" in tips
        assert "symmetrical" in tips


def test_cli_lighten_with_brief_and_init_job_flags(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    rc = main(["init-job", "block", "--use-case", "dirty", "--material", "petg", "--minimize-material", "--cutout-shape", "hexagon", "--json"])
    assert rc == 0
    job = Path(json.loads(capsys.readouterr().out)["job_dir"])
    brief = json.loads((job / "brief.json").read_text())
    assert brief["minimize_material"] is True and brief["cutout_shape"] == "hexagon"
    base = _solid_block(job, "base.stl")
    out = job / "light.stl"
    rc2 = main(["lighten", str(base), "-o", str(out), "--brief", str(job / "brief.json"), "--json"])
    assert rc2 == 0
    info = json.loads(capsys.readouterr().out)
    assert info["cutout_shape"] == "hexagon"
    assert info["symmetry_axes"] == ["x", "y"]
    assert info["removed_fraction"] <= info["max_reduction"] + 1e-6
    # dirty-workshop derives sturdier defaults
    assert info["max_reduction"] == 0.30
    assert info["target_reduction"] == 0.20
    assert info["strut_mm"] >= 2.4
    # explicit --shape overrides brief shape
    rc3 = main(["lighten", str(base), "-o", str(job / "circle.stl"), "--brief", str(job / "brief.json"), "--shape", "circle", "--json"])
    assert rc3 == 0
    info2 = json.loads(capsys.readouterr().out)
    assert info2["cutout_shape"] == "circle"
    # minimizing disabled in brief adds warning
    (job / "brief.json").write_text(json.dumps({"name": "b", "use_case": "household", "minimize_material": False}))
    rc4 = main(["lighten", str(base), "-o", str(job / "warn.stl"), "--brief", str(job / "brief.json"), "--json"])
    assert rc4 == 0
    info3 = json.loads(capsys.readouterr().out)
    assert any("minimize_material is false" in w for w in info3["warnings"])


def test_lighten_axis_x_roundtrip(tmp_path):
    from threedps.lightweight import voronoi_lighten

    base = _solid_block(tmp_path)
    out = tmp_path / "x.stl"
    info = voronoi_lighten(base, out, axis="x", shape="square", strut_mm=3, margin_mm=3, cell_mm=6, target_reduction=0.15, max_reduction=0.25, allow_no_saving=True)
    assert info["watertight"] is True
    assert info["removed_fraction"] > 0
    m = load_mesh(out)
    assert m.is_watertight
    assert m.extents[0] == pytest.approx(40, abs=0.2)


def test_lighten_skeleton_style_organic_rib_network(tmp_path, capsys):
    from threedps.lightweight import voronoi_lighten

    base = _solid_block(tmp_path, name="block60.stl", size=(60, 60, 10))
    out = tmp_path / "skeleton.stl"
    info = voronoi_lighten(
        base, out, shape="organic", style="auto", target_reduction=0.50, max_reduction=0.65,
        strut_mm=2.8, margin_mm=3.0, cell_mm=16.0, allow_no_saving=True,
    )
    assert info["style"] == "skeleton"
    assert info["style_requested"] == "auto"
    assert info["watertight"] is True
    assert info["cutouts_applied"] > 0
    assert 0.30 < info["removed_fraction"] <= 0.65 + 1e-6
    assert info["symmetry_axes"] == ["x", "y"]
    assert any("topology" in w.lower() for w in info["warnings"])
    cs = info["cutout_centroids"]
    assert cs

    def has(x, y):
        return any(abs(c["u"] - x) <= 0.8 and abs(c["v"] - y) <= 0.8 for c in cs)

    for c in cs:
        assert has(60.0 - c["u"], c["v"])
        assert has(c["u"], 60.0 - c["v"])
    m = load_mesh(out)
    assert m.is_watertight and m.is_volume

    # skeleton style with target above the requested cap thickens struts or stays under cap
    info2 = voronoi_lighten(
        base, tmp_path / "skeleton_cap.stl", shape="organic", style="skeleton",
        target_reduction=0.45, max_reduction=0.50, strut_mm=2.4, margin_mm=3.0, cell_mm=16.0,
    )
    assert info2["style"] == "skeleton"
    assert info2["removed_fraction"] <= 0.50 + 1e-6
    assert info2["strut_mm"] >= 2.4
    assert info2["watertight"] is True


def test_cli_lighten_skeleton_defaults(tmp_path, capsys):
    base = _solid_block(tmp_path, name="block60.stl", size=(60, 60, 10))
    out = tmp_path / "skel.stl"
    rc = main(["lighten", str(base), "-o", str(out), "--target-reduction", "0.5", "--allow-no-saving", "--json"])
    assert rc == 0, capsys.readouterr()
    info = json.loads(capsys.readouterr().out)
    assert info["style"] == "skeleton"
    assert info["target_reduction"] == 0.5
    assert info["max_reduction"] == 0.65
    assert info["strut_mm"] >= 2.8
    assert info["cell_mm"] == 16.0
    assert info["watertight"] is True
    assert info["removed_fraction"] > 0.2

    # explicit cells style still works and keeps old caps
    rc2 = main(["lighten", str(base), "-o", str(tmp_path / "cells.stl"), "--style", "cells", "--json"])
    assert rc2 == 0
    info2 = json.loads(capsys.readouterr().out)
    assert info2["style"] == "cells"
    assert info2["max_reduction"] == 0.35
    assert info2["cell_mm"] == 12.0
