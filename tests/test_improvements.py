import json
import subprocess

from conftest import write_box_stl

from threedps import paths as pths
from threedps.brief import normalize_brief
from threedps.cli import main
from threedps.report import build_improvements, compare, render_summary
from threedps.setup_logic import doctor
from threedps.verify import verify_model


def _verify(path, **brief):
    return verify_model(path, normalize_brief({"use_case": "household", "material": "pla", **brief}), slice_enabled=False)


def test_default_output_is_git_ignored(fixtures, tmp_path, capsys):
    repo = fixtures["dir"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    assert main(["verify", str(fixtures["cube"]), "--no-slice"]) == 0
    assert "Since last run" not in capsys.readouterr().out
    assert main(["verify", str(fixtures["cube"]), "--no-slice"]) == 0
    assert "Since last run: no material change" in capsys.readouterr().out
    out = repo / "3dps-output" / "cube"
    assert sorted(p.name for p in out.iterdir()) == [
        "brief.json", "changes.jpg", "changes.svg", "history.npz", "report.json"
    ]
    status = subprocess.run(
        ["git", "-C", str(repo), "status", "--short", "-uall"], capture_output=True, text=True, check=True
    ).stdout
    assert "cube.stl" in status
    assert "3dps-output" not in status


def test_default_coupon_is_git_ignored(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["coupon"]) == 0
    assert (tmp_path / "3dps-output" / "coupon.stl").exists()
    assert (tmp_path / "3dps-output" / ".gitignore").read_text() == "*\n"


def test_explicit_out_never_writes_gitignore(fixtures, tmp_path):
    verify_model(fixtures["cube"], normalize_brief({}), out_dir=tmp_path / "mine", slice_enabled=False)
    assert not (tmp_path / "mine" / ".gitignore").exists()


def test_legacy_saved_brief_keeps_its_safety_gate(fixtures, capsys):
    legacy = fixtures["dir"] / "cube.verify"
    legacy.mkdir()
    (legacy / "brief.json").write_text(json.dumps({"use_case": "food-contact", "material": "petg"}))
    assert main(["verify", str(fixtures["cube"]), "--no-slice"]) == 1
    assert "SAFETY GATE" in capsys.readouterr().out


def test_savings_since_last_and_first_run(tmp_path):
    part = tmp_path / "part.stl"
    grams = []
    for height in (20, 15, 10):
        write_box_stl(part, 0, 0, 0, 20, 20, height)
        report = _verify(part)
        grams.append(report["material_report"]["estimated"]["per_unit_g"])
    last, first = report["changes"]["since_last"], report["changes"]["since_first"]
    assert last["basis"] == "estimated"
    assert last["saved_g"] == round(grams[1] - grams[2], 2) > 0
    assert first["saved_g"] == round(grams[0] - grams[2], 2) > last["saved_g"]
    text = render_summary(report)
    assert "Since last run: saved" in text and "Since first run: saved" in text
    write_box_stl(part, 0, 0, 0, 20, 20, 30)
    assert "g more" in render_summary(_verify(part))


def test_quantity_change_is_not_a_material_change(fixtures):
    _verify(fixtures["cube"], quantity=1)
    assert _verify(fixtures["cube"], quantity=5)["changes"]["since_last"]["saved_g"] == 0


def test_broken_mesh_grams_never_count_as_savings(tmp_path, fixtures):
    part = tmp_path / "part.stl"
    part.write_bytes(fixtures["missing_face"].read_bytes())
    _verify(part)
    part.write_bytes(fixtures["cube"].read_bytes())
    report = _verify(part)
    change = report["changes"]["since_last"]
    assert change["basis"] is None and "saved_g" not in change
    assert "MESH-001" in change["resolved"]
    assert report["first_run"]["estimated_g"] is not None


def _snap(sliced_g, estimated_g, issues=()):
    return {
        "verdict": "x", "sliced_g": sliced_g, "sliced_min": None, "estimated_g": estimated_g,
        "estimated_min": None, "settings": {}, "issues": {i: i for i in issues},
    }


def test_compare_never_mixes_sliced_and_estimated():
    change = compare(_snap(10.0, 8.0, ["SLICE-002"]), _snap(None, 7.0))
    assert (change["basis"], change["saved_g"]) == ("estimated", 1.0)
    assert change["resolved"] == {}
    assert compare(_snap(10.0, 8.0), _snap(9.0, 8.5))["saved_g"] == 1.0


def test_auto_mode_still_asks_for_user_decisions(fixtures):
    report = _verify(fixtures["overhang_t"], max_material_g=0.5, clearances=[{"name": "lid", "kind": "snug"}])
    assert all(i["needs_user"] for i in build_improvements(report, "ask"))
    auto = {i["id"]: i for i in build_improvements(report, "auto")}
    assert auto["SUP-002"]["needs_user"] is False and auto["SUP-002"]["saves_g"] > 0
    assert auto["BUD-001"]["needs_user"] and auto["FIT-0"]["needs_user"] and auto["SAVE-WALLS"]["needs_user"]
    report["brief"]["load"] = "static"
    assert {i["id"]: i for i in build_improvements(report, "auto")}["SUP-002"]["needs_user"]


def test_improvement_preference_roundtrip(fixtures, capsys):
    def check():
        return {c["name"]: c for c in doctor()["checks"]}["improvement_mode"]["ok"]

    assert check() is False
    assert _verify(fixtures["cube"])["improvement_mode"] == "ask"
    assert main(["setup", "preferences", "--improvements", "auto"]) == 0
    assert check() is True
    assert _verify(fixtures["cube"])["improvement_mode"] == "auto"
    assert main(["setup", "preferences", "--improvements", "always"]) == 2
    assert pths.load_config()["defaults"]["improvement_mode"] == "auto"
