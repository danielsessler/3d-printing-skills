"""The print log and what later checks learn from it."""

from __future__ import annotations

import json

import pytest

from threedps import outcomes
from threedps.cli import main

NOW = {"material": "petg", "nozzle_mm": 0.4, "printer": None, "footprint_mm": 200.0, "slenderness": 2.0, "overhang_deg": 50.0, "walls": 3, "infill_pct": 15, "use_case": "household"}


def record(number, result="success", **more):
    about = {**NOW, **more.pop("conditions", {})}
    return {"id": number, "at": "2030-01-01T00:00:00", "part": f"part {number}", "result": result, "problems": [], "solved": [], "fix": None, "fits": [], "notes": None, "conditions": about, **more}


def ids(records, now=NOW, clearances=None):
    return [(x["id"], x["severity"]) for x in outcomes.lessons(records, now, clearances)]


def test_open_problem_warns_and_a_fix_turns_it_into_a_note():
    failed = record(1, "fail", problems=["warping"])
    assert ids([failed]) == [("LEARN-WARPING", "warning")]
    fixed = record(2, solved=["warping"], fix="8 mm brim")
    assert ids([failed, fixed]) == [("LEARN-WARPING", "info")]
    assert "8 mm brim" in outcomes.lessons([failed, fixed], NOW)[0]["message"]
    again = record(3, "fail", problems=["warping"])
    found = outcomes.lessons([failed, fixed, again], NOW)[0]
    assert found["severity"] == "warning"
    assert "Tried so far: 8 mm brim" in found["message"]


def test_lessons_only_apply_to_parts_that_ask_as_much():
    failed = record(1, "fail", problems=["warping"])
    assert ids([failed], {**NOW, "footprint_mm": 60.0}) == []
    small = record(2, conditions={"footprint_mm": 60.0})
    assert ids([failed, small]) == [("LEARN-WARPING", "warning")]
    large = record(2, conditions={"footprint_mm": 210.0})
    assert ids([failed, large]) == []


def test_other_materials_nozzles_and_printers_do_not_count():
    for different in ({"material": "pla"}, {"nozzle_mm": 0.6}):
        assert ids([record(1, "fail", problems=["stringing"], conditions=different)]) == []
    other = record(1, "fail", problems=["stringing"], conditions={"printer": "one"})
    assert ids([other], {**NOW, "printer": "two"}) == []
    assert ids([other], {**NOW, "printer": "one"}) == [("LEARN-STRINGING", "warning")]


def test_a_stronger_part_is_not_warned_about_breaking():
    broke = record(1, "fail", problems=["broke"])
    assert ids([broke]) == [("LEARN-BROKE", "warning")]
    assert ids([broke], {**NOW, "walls": 4}) == []


def fit(kind, gap, result):
    return {"kind": kind, "gap_mm": gap, "result": result}


def test_gaps_are_learned_and_contradicted():
    good = record(1, fits=[fit("sliding", 0.25, "good")])
    assert outcomes.learned_clearances([good], NOW) == {"sliding": 0.25}
    tight = record(2, fits=[fit("sliding", 0.25, "tight")])
    assert outcomes.learned_clearances([good, tight], NOW) == {}
    looser = record(2, fits=[fit("sliding", 0.2, "tight")])
    assert outcomes.learned_clearances([good, looser], NOW) == {"sliding": 0.25}


def test_known_bad_gaps_warn():
    past = [record(1, fits=[fit("sliding", 0.2, "tight")]), record(2, fits=[fit("sliding", 0.4, "loose")])]
    joint = {"name": "rail", "kind": "sliding", "designed_mm": 0.2}
    found = outcomes.lessons(past, NOW, [joint])
    assert [x["id"] for x in found] == ["LEARN-FIT"]
    assert "0.30" in found[0]["fix"]
    assert outcomes.lessons(past, NOW, [{**joint, "designed_mm": 0.3}]) == []


def test_log_command_teaches_verify(fixtures, tmp_path, capsys):
    cube, brief = str(fixtures["cube"]), tmp_path / "brief.json"
    brief.write_text(json.dumps({"material": "petg", "use_case": "decorative", "clearances": [{"name": "rail", "kind": "sliding", "designed_mm": 0.25}]}))
    verify = ["verify", cube, "--brief", str(brief), "--no-slice", "--no-renders"]
    assert main(verify) == 1  # the gap is not calibrated
    capsys.readouterr()
    assert main(["log", "add", cube, "--result", "success", "--fit", "rail=good"]) == 0
    assert "0.25 mm per side gives a good sliding fit" in capsys.readouterr().out
    assert main(verify) == 0
    capsys.readouterr()

    assert main(["log", "add", cube, "--result", "fail", "--problem", "stringing"]) == 0
    assert main(verify) == 1
    assert "LEARN-STRINGING" in capsys.readouterr().out
    assert main(["log", "add", cube, "--result", "success", "--solved", "stringing", "--fix", "dried the filament"]) == 0
    assert main(verify) == 0
    assert "What helped: dried the filament" in capsys.readouterr().out

    assert main(["log", "show", "--material", "petg"]) == 0
    text = capsys.readouterr().out
    assert "2 of 3 prints went well" in text
    assert "sliding 0.25 mm" in text
    assert main(["log", "remove", "1"]) == 0
    assert main(verify) == 1  # what was learned is gone again


def test_calibration_goes_before_the_log(fixtures, tmp_path):
    brief = tmp_path / "brief.json"
    brief.write_text(json.dumps({"material": "petg", "clearances": [{"name": "rail", "kind": "sliding", "designed_mm": 0.25}]}))
    outcomes.add_record(result="success", material="petg", fits=["sliding:0.25=good"])
    assert main(["calibrate", "record", "--material", "petg", "--clearance-kind", "sliding", "--clearance-mm", "0.35"]) == 0
    assert main(["verify", str(fixtures["cube"]), "--brief", str(brief), "--no-slice", "--no-renders"]) == 2


@pytest.mark.parametrize(
    "extra",
    [["--solved", "warping"], ["--fit", "rail=good"], ["--fit", "sliding:x=good"], ["--fit", "sliding:0.2=ok"], ["--problem", "warping", "--solved", "warping", "--fix", "x"]],
)
def test_bad_entries_are_rejected_and_nothing_is_saved(extra):
    assert main(["log", "add", "--result", "success", "--material", "petg", *extra]) == 2
    assert not outcomes.log_path().exists()


def test_damaged_log_is_kept_and_reported(fixtures, capsys):
    path = outcomes.log_path()
    path.parent.mkdir(parents=True)
    path.write_text("{broken")
    assert main(["log", "add", "--result", "success", "--material", "petg"]) == 2
    assert path.read_text() == "{broken"
    capsys.readouterr()
    main(["verify", str(fixtures["cube"]), "--no-slice", "--no-renders"])
    assert "Earlier prints were not used" in capsys.readouterr().out
