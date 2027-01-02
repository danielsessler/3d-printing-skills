import json
from pathlib import Path

import pytest

from threedps import paths as pths
from threedps.cli import main
from threedps.setup_logic import configure, detect_environment, doctor, preset_listing
from threedps.slicers import ProfileIndex, detect_slicers, normalize_backend, select_filament, select_machine, select_process


def test_cli_presets_json(capsys):
    rc = main(["presets", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert "dirty-workshop" in data["use_cases"]
    assert "petg" in data["materials"]
    assert data["materials_disclaimer"]


def test_cli_init_job_and_template_runs(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    rc = main(["init-job", "cable-clip", "--use-case", "dirty", "--material", "petg", "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    job = Path(out["job_dir"])
    assert (job / "brief.json").exists()
    assert (job / "part.py").exists()
    brief = json.loads((job / "brief.json").read_text())
    assert brief["use_case"] == "dirty-workshop"
    assert brief["material"] == "petg"
    assert brief["assumptions"]
    # The generated template is valid Python that runs and exports a watertight STL
    import subprocess
    import sys

    proc = subprocess.run([sys.executable, str(job / "part.py")], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert (job / "part.stl").exists()
    info = json.loads(proc.stdout.strip().splitlines()[-1])
    assert info["watertight"] is True
    assert info["extents_mm"] == [40.0, 25.0, 12.0]
    from threedps.mesh import load_mesh

    assert load_mesh(job / "part.stl").is_watertight


def test_cli_verify_static_and_fail_codes(fixtures, tmp_path, capsys):
    rc = main(["verify", str(fixtures["cube"]), "--out", str(tmp_path / "v1"), "--no-slice", "--no-preview", "--use-case", "household", "--material", "pla", "--json"])
    assert rc == 0
    report = json.loads(capsys.readouterr().out)
    assert report["verdict"] == "PASS (static)"
    rc2 = main(["verify", str(fixtures["overhang_t"]), "--out", str(tmp_path / "v2"), "--no-slice", "--no-preview", "--use-case", "household", "--material", "pla", "--json"])
    assert rc2 == 3
    report2 = json.loads(capsys.readouterr().out)
    assert report2["verdict"] == "NEEDS SUPPORTS"
    rc3 = main(["verify", str(fixtures["thin_wall"]), "--out", str(tmp_path / "v3"), "--no-slice", "--no-preview", "--use-case", "household", "--material", "pla", "--json"])
    assert rc3 == 2
    capsys.readouterr()


def test_cli_verify_brief_file(fixtures, tmp_path, capsys):
    brief = {
        "name": "cube",
        "use_case": "household",
        "material": "pla",
        "max_material_g": 1.0,
    }
    bpath = tmp_path / "brief.json"
    bpath.write_text(json.dumps(brief))
    rc = main(["verify", str(fixtures["cube"]), "--brief", str(bpath), "--out", str(tmp_path / "out"), "--no-slice", "--no-preview", "--json"])
    assert rc == 1  # heuristic budget overrun -> CAUTION
    report = json.loads(capsys.readouterr().out)
    assert report["verdict"].startswith("CAUTION")
    assert any(f["id"] == "BUD-001" for f in report["findings"])
    # assumptions from brief are kept; no default brief written over the supplied one
    assert not (tmp_path / "out" / "brief.json").exists()


def test_cli_coupon_and_calibrate(tmp_path, capsys):
    rc = main(["coupon", "--out", str(tmp_path / "c.stl"), "--json"])
    assert rc == 0
    info = json.loads(capsys.readouterr().out)
    assert Path(info["file"]).exists()
    rc2 = main(["calibrate", "record", "--clearance-kind", "snug", "--measured-mm", "0.15", "--notes", "test", "--json"])
    assert rc2 == 0
    capsys.readouterr()
    cfg = pths.load_config()
    assert cfg["calibration"]["clearance_mm"]["snug"] == 0.15
    rc3 = main(["calibrate", "show", "--json"])
    assert rc3 == 0
    data = json.loads(capsys.readouterr().out)
    assert data["clearance_mm"]["snug"] == 0.15


def test_setup_detect_cli(capsys):
    rc = main(["setup", "detect", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["config_dir"].startswith("/")
    assert isinstance(data["slicers"], list)


def test_doctor_reports_missing_env_in_isolated_dir(capsys):
    rc = main(["doctor", "--json"])
    assert rc == 1
    data = json.loads(capsys.readouterr().out)
    checks = {c["name"]: c for c in data["checks"]}
    assert checks["shared_venv"]["ok"] is False
    assert checks["slicer_installed"]["ok"] == bool(detect_slicers())


def test_setup_script_help():
    script = Path(__file__).resolve().parents[1] / "skills/setup-3d-printing/scripts/setup.py"
    import subprocess
    import sys

    proc = subprocess.run([sys.executable, str(script), "--help"], capture_output=True, text=True)
    assert proc.returncode == 0
    assert "--install-orcaslicer" in proc.stdout
    assert "--yes" in proc.stdout


def test_slicer_detection_and_normalization():
    assert normalize_backend("bambu") == "bambu-studio"
    assert normalize_backend("orca") == "orcaslicer"
    assert normalize_backend("prusa") == "prusaslicer"
    detected = detect_slicers()
    for info in detected:
        assert info["backend"] in {"bambu-studio", "orcaslicer", "prusaslicer"}
        assert Path(info["path"]).exists()
        assert isinstance(info["profile_roots"], list)


@pytest.fixture
def json_slicer():
    detected = [d for d in detect_slicers() if d["backend"] in {"bambu-studio", "orcaslicer"} and d.get("profile_roots")]
    if not detected:
        pytest.skip("No JSON-preset slicer installed")
    return detected[0]


def _any_printer(slicer):
    names = ProfileIndex(slicer["profile_roots"]).names("machine")
    return sorted((n for n in names if n.endswith(" 0.4 nozzle")), key=lambda n: (len(n), n))[0].removesuffix(" 0.4 nozzle")


def test_profile_resolution_and_selection(json_slicer):
    idx = ProfileIndex(json_slicer["profile_roots"])
    machines = idx.names("machine")
    assert machines
    machine = select_machine(idx, _any_printer(json_slicer), 0.4)
    assert machine in machines
    resolved = idx.resolve(machine)
    assert resolved.get("type") == "machine"
    process = select_process(idx, layer_height_mm=0.2, nozzle_mm=0.4, machine_name=machine)
    rp = idx.resolve(process)
    cp = rp.get("compatible_printers")
    assert not cp or machine in cp
    filament = select_filament(idx, "pla", machine)
    rf = idx.resolve(filament)
    assert rf.get("filament_density")


def test_configure_and_headless_slice_integration(json_slicer, fixtures, tmp_path):
    result = configure(backend=json_slicer["backend"], printer_name=_any_printer(json_slicer), nozzle_mm=0.4, layer_height_mm=0.2, material="pla")
    assert result["saved"] is True
    assert Path(result["config_path"]).exists()
    cfg = pths.load_config()
    assert cfg["slicer"]["presets"]["machine"]
    assert cfg["printer"]["bed_mm"][0] > 0
    listing = preset_listing(json_slicer["backend"], kind="machine", match=None)
    assert listing["machine"]

    from threedps.brief import normalize_brief
    from threedps.verify import verify_model

    brief = normalize_brief({"use_case": "household", "material": "pla"})
    report = verify_model(fixtures["cube"], brief, cfg, out_dir=tmp_path / "sliced", preview=True)
    assert report["slice_attempt"]["available"] is True
    assert report["slice"] is not None
    assert report["slice"]["failed"] is False
    assert Path(report["slice"]["artifact_gcode"]).exists()
    assert Path(report["slice"]["artifact_3mf"]).exists()
    assert report["slice"]["total_g"] and report["slice"]["total_g"] > 0
    assert report["slice"]["time_min"] and report["slice"]["time_min"] > 0
    assert report["verdict"] == "READY (sliced)"
    assert (tmp_path / "sliced" / "preview.svg").exists()
    # Safety gate on a successful slice stays CAUTION
    food = normalize_brief({"use_case": "food-contact", "material": "petg"})
    report2 = verify_model(fixtures["cube"], food, cfg, out_dir=tmp_path / "food_sliced", preview=False)
    assert report2["slice_attempt"]["available"] is True
    assert report2["verdict"].startswith("CAUTION")
    assert report2["safety_gate"] is True

    # PETG on an explicitly requested machine (catches bed-plate-type and printer matching bugs)
    roots = json_slicer["profile_roots"]
    idx = ProfileIndex(roots)
    machines = idx.names("machine")
    chosen = None
    for n in machines:
        if "0.4 nozzle" not in n.lower():
            continue
        if json_slicer["backend"] == "bambu-studio" and not n.lower().startswith("bambu lab"):
            continue
        chosen = n
        break
    if chosen:
        printer_name = chosen.replace(" 0.4 nozzle", "").strip()
        res = configure(backend=json_slicer["backend"], printer_name=printer_name, nozzle_mm=0.4, layer_height_mm=0.2, material="petg")
        assert res["presets"]["machine"] == chosen
        cfg2 = pths.load_config()
        if json_slicer["backend"] in {"bambu-studio", "orcaslicer"}:
            assert cfg2["slicer"].get("bed_type")
        petg = normalize_brief({"use_case": "household", "material": "petg"})
        report3 = verify_model(fixtures["cube"], petg, cfg2, out_dir=tmp_path / "petg_sliced", preview=False)
        assert report3["slice_attempt"]["available"] is True
        assert report3["slice"] is not None
        assert report3["slice"]["failed"] is False, report3["slice"].get("error")
        assert report3["slice"]["total_g"] and report3["slice"]["total_g"] > 0
        assert report3["slice"]["profiles_used"]["machine"] == chosen
        assert report3["slice"]["bed_type"]
