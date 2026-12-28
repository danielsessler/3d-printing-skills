import json

import pytest

from threedps.brief import (
    BriefError,
    apply_config_defaults,
    brief_template,
    normalize_brief,
    normalize_material,
    save_brief,
    load_brief,
)
from threedps.data import resolve_use_case, use_case_info
from threedps.paths import default_config


def test_defaults_fill_and_valid_use_case_alias():
    b = normalize_brief({"use_case": "dirty"})
    assert b["use_case"] == "dirty-workshop"
    assert b["environment"] == "indoor"
    assert b["supports_allowed"] is False
    assert b["quantity"] == 1
    assert b["efficiency_priority"] == "strength_per_gram"
    assert b["nozzle_mm"] == 0.4
    assert b["layer_height_mm"] == 0.2


def test_material_alias_and_auto():
    assert normalize_material("Nylon") == "pa"
    assert normalize_material("recommend") is None
    assert normalize_material(None) is None
    with pytest.raises(BriefError):
        normalize_material("unobtanium")


@pytest.mark.parametrize(
    "field,value",
    [
        ("environment", "lava"),
        ("load", "explosive"),
        ("load_direction", "diagonal"),
        ("safety_category", "yolo"),
        ("cosmetic_priority", "extreme"),
        ("efficiency_priority", "fastest"),
        ("use_case", "unknown"),
        ("nozzle_mm", -1),
        ("layer_height_mm", 0),
    ],
)
def test_invalid_values_raise(field, value):
    with pytest.raises(BriefError):
        normalize_brief({field: value})


def test_layer_height_cannot_exceed_nozzle():
    with pytest.raises(BriefError):
        normalize_brief({"nozzle_mm": 0.4, "layer_height_mm": 0.6})


def test_bed_and_bodies_validation():
    b = normalize_brief({"bed_mm": [200, 200, 200], "bodies": 2})
    assert b["bed_mm"] == [200.0, 200.0, 200.0]
    assert b["bodies"] == 2
    with pytest.raises(BriefError):
        normalize_brief({"bed_mm": [1, 2]})
    with pytest.raises(BriefError):
        normalize_brief({"bodies": 0})


def test_brief_round_trip(tmp_path):
    b = brief_template("part")
    b["clearances"] = [{"name": "lid", "kind": "snug", "measured_mm": 0.15}]
    p = save_brief(b, tmp_path / "brief.json")
    loaded = load_brief(p)
    assert loaded["name"] == "part"
    assert loaded["clearances"][0]["kind"] == "snug"
    assert json.loads(p.read_text())["schema_version"] == 1


def test_apply_config_defaults_fills_printer_bed_and_calibration():
    cfg = default_config()
    cfg["printer"] = {"name": "Test Printer", "bed_mm": [200, 200, 180], "nozzle_mm": 0.4}
    cfg["calibration"]["clearance_mm"]["snug"] = 0.2
    b = normalize_brief({"use_case": "household"})
    merged = apply_config_defaults(b, cfg)
    assert merged["printer"] == "Test Printer"
    assert merged["bed_mm"] == [200, 200, 180]
    assert merged["calibration_overrides"]["clearance_mm"]["snug"] == 0.2
    # brief overrides config calibration
    b2 = normalize_brief({"calibration_overrides": {"max_overhang_deg": 52}})
    merged2 = apply_config_defaults(b2, cfg)
    assert merged2["calibration_overrides"]["max_overhang_deg"] == 52


def test_use_case_alias_resolution():
    assert resolve_use_case("rough") == "dirty-workshop"
    assert resolve_use_case("food") == "food-contact"
    assert resolve_use_case("toy") == "child-toy"
    preset = use_case_info("dirty")
    assert preset["min_wall_mm"] == 1.6
    assert preset["infill_pct"] == 25
    assert preset["supports_policy"] == "avoid"
    assert "petg" in preset["material_preferences"]
