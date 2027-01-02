import json

import pytest

from threedps.brief import BriefError, normalize_brief
from threedps.cli import main
from threedps.data import STRENGTHS, use_case_info
from threedps.rules import print_settings
from threedps.strength import compare_strengths, render_strengths
from threedps.verify import verify_model


def test_chosen_strength_replaces_the_preset():
    for strength, expected in ((None, (4, 30)), ("normal", (3, 15)), ("LIGHT", (2, 10))):
        brief = normalize_brief({"use_case": "mechanical-load", "strength": strength})
        assert print_settings(brief, use_case_info("mechanical-load")) == expected
    with pytest.raises(BriefError, match="strength"):
        normalize_brief({"strength": "overkill"})


def test_normal_matches_the_household_preset():
    """Everyday holders must not need a special choice to print at normal strength."""
    assert print_settings(normalize_brief({"use_case": "household"}), use_case_info("household")) == STRENGTHS["normal"]


@pytest.mark.parametrize("use_case,strength,warned", [
    ("mechanical-load", "normal", True),
    ("mechanical-load", "strong", False),
    ("household", "normal", False),
    ("household", "strong", False),
    ("household", "light", True),
])
def test_strength_below_the_use_case_is_reported_not_blocked(fixtures, tmp_path, use_case, strength, warned):
    brief = normalize_brief(
        {"use_case": use_case, "strength": strength, "material": "petg", "load": "static", "load_direction": "xy"}
    )
    report = verify_model(fixtures["cube"], brief, {}, out_dir=tmp_path / "out", slice_enabled=False)
    found = [f["severity"] for f in report["findings"] if f["id"] == "STR-001"]
    assert found == (["warning"] if warned else [])
    assert report["verdict"] != "FAIL"
    used = report["material_report"]["estimated"]["settings_used"]
    assert (used["perimeters"], used["infill_pct"]) == STRENGTHS[strength]
    # The user already decided, so fewer walls are not suggested again.
    assert "SAVE-WALLS" not in {i["id"] for i in report["improvements"]}


def test_comparison_falls_back_to_marked_estimates(fixtures):
    result = compare_strengths(fixtures["cube"], normalize_brief({"use_case": "mechanical-load"}), {}, slice_enabled=False)
    grams = [level["grams"] for level in result["levels"]]
    assert result["basis"] == "estimated" and grams == sorted(grams) and grams[0] < grams[-1]
    text = render_strengths(result)
    assert "strong  4 walls, 30% infill" in text.split("← current")[0].splitlines()[-1]
    assert "Not sliced" in text and "min" not in text.split("Not sliced")[0].split("infill: ")[1]


def test_comparison_never_mixes_slices_and_estimates(fixtures, monkeypatch):
    import threedps.strength as S

    calls = []

    def fake(stl, out, **kwargs):
        calls.append(kwargs["perimeters"])
        if len(calls) == 3:
            return {"available": True, "failed": True, "error": "slicer broke"}
        return {"available": True, "failed": False, "total_g": 999.0, "time_min": 1.0}

    monkeypatch.setattr(S, "slice_model", fake)
    result = compare_strengths(fixtures["cube"], normalize_brief({}), {})
    assert calls == [2, 3, 4]
    assert result["basis"] == "estimated" and result["not_sliced"] == "slicer broke"
    assert all(level["grams"] < 999 for level in result["levels"])


def test_strength_command_writes_nothing(fixtures, capsys):
    before = sorted(fixtures["dir"].rglob("*"))
    assert main(["strength", str(fixtures["cube"]), "--no-slice", "--json"]) == 0
    assert [level["strength"] for level in json.loads(capsys.readouterr().out)["levels"]] == list(STRENGTHS)
    assert sorted(fixtures["dir"].rglob("*")) == before
    assert main(["strength", str(fixtures["dir"] / "gone.stl")]) == 2


def test_strength_can_be_set_for_a_job_and_for_one_run(fixtures, tmp_path, capsys):
    assert main(["init-job", "clip", "--out", str(tmp_path / "clip"), "--strength", "light"]) == 0
    assert json.loads((tmp_path / "clip" / "brief.json").read_text())["strength"] == "light"
    capsys.readouterr()
    main(["verify", str(fixtures["cube"]), "--no-slice", "--no-renders", "--strength", "strong", "--json"])
    assert json.loads(capsys.readouterr().out)["snapshot"]["settings"]["perimeters"] == 4


def test_pieces_are_added_up_and_repeats_counted(fixtures, capsys):
    cube, thin = str(fixtures["cube"]), str(fixtures["overhang_t"])

    def grams(*files):
        assert main(["strength", *files, "--no-slice", "--json"]) == 0
        return [level["grams"] for level in json.loads(capsys.readouterr().out)["levels"]]

    one, other = grams(cube), grams(thin)
    assert grams(cube, thin, cube) == pytest.approx([2 * a + b for a, b in zip(one, other)])
    main(["strength", cube, cube, "--no-slice"])
    assert "for all 2 pieces" in capsys.readouterr().out


def test_a_piece_printed_twice_is_verified_once(fixtures, tmp_path, capsys):
    main(["verify", str(fixtures["cube"]), str(fixtures["cube"]), "--no-slice", "--no-renders", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert len(data["pieces"]) == 1
    single = data["pieces"][0]["material_report"]["estimated"]
    assert data["combined"]["total_g"] == pytest.approx(2 * single["per_unit_g"], abs=0.02)


def test_pieces_share_one_print_file_when_the_slicer_can(fixtures, tmp_path, capsys, monkeypatch):
    import threedps.verify as V

    calls = []

    def fake(stl, out, *, more=None, **kwargs):
        calls.append([stl.name if hasattr(stl, "name") else str(stl), *(p.name for p in more or [])])
        out.mkdir(parents=True, exist_ok=True)
        return {"available": True, "failed": False, "total_g": 5.0, "time_min": 10.0, "warnings": [], "artifact_3mf": str(out / "ready.3mf")}

    monkeypatch.setattr(V, "slice_model", fake)
    cube, thin = str(fixtures["cube"]), str(fixtures["thin_wall"])
    main(["verify", cube, thin, cube, "--no-renders"])
    out = capsys.readouterr().out
    assert calls[-1] == ["cube.stl", "cube.stl", "thin_wall.stl"]
    assert "One print file with all pieces: " in out and "all-pieces/ready.3mf" in out
