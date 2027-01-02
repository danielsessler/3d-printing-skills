import pytest

from threedps.brief import normalize_brief
from threedps.mesh import analyze_mesh, load_mesh
from threedps.rules import (
    TIER_CAUTION,
    TIER_FAIL,
    TIER_PASS,
    TIER_READY,
    TIER_SUPPORTS,
    estimate_material,
    evaluate,
)


def _metrics(fixtures, name, **kw):
    return analyze_mesh(load_mesh(fixtures[name]), **kw)


def _ids(report):
    return {f["id"]: f for f in report["findings"]}


def test_clean_cube_household_static_pass(fixtures):
    brief = normalize_brief({"use_case": "household", "material": "pla"})
    r = evaluate(brief, _metrics(fixtures, "cube"))
    assert r["verdict"] == TIER_PASS, r["findings"]


def test_slice_success_upgrades_to_ready(fixtures):
    brief = normalize_brief({"use_case": "household", "material": "pla"})
    sl = {"backend": "bambu-studio", "failed": False, "warnings": [], "total_g": 4.1, "time_min": 9.0, "supports_enabled": False}
    r = evaluate(brief, _metrics(fixtures, "cube"), slice_result=sl)
    assert r["verdict"] == TIER_READY
    assert r["material_report"]["sliced"]["total_g"] == 4.1


def test_slice_warning_and_failure(fixtures):
    brief = normalize_brief({"use_case": "household", "material": "pla"})
    base = {"backend": "bambu-studio", "total_g": 4.1, "time_min": 9.0, "supports_enabled": False}
    r = evaluate(brief, _metrics(fixtures, "cube"), slice_result={**base, "failed": False, "warnings": ["overhang risk"]})
    assert r["verdict"] == TIER_CAUTION
    assert "SLICE-002" in _ids(r)
    r2 = evaluate(brief, _metrics(fixtures, "cube"), slice_result={**base, "failed": True, "error": "boom", "warnings": []})
    assert r2["verdict"] == TIER_FAIL
    assert "SLICE-001" in _ids(r2)


def test_broken_mesh_fails(fixtures):
    brief = normalize_brief({"use_case": "household", "material": "pla"})
    r = evaluate(brief, _metrics(fixtures, "missing_face"))
    assert r["verdict"] == TIER_FAIL
    assert "MESH-001" in _ids(r)


def test_overhang_supports_policy(fixtures):
    metrics = _metrics(fixtures, "overhang_t")
    base = {"use_case": "household", "material": "pla"}
    undecided = evaluate(normalize_brief(base), metrics)
    assert undecided["verdict"] == TIER_SUPPORTS
    assert undecided["counts"]["errors"] == 0 and undecided["counts"]["decisions"] == 1
    assert "not decided" in _ids(undecided)["SUP-002"]["message"]
    gated = evaluate(normalize_brief({**base, "safety_category": "food"}), metrics)
    assert gated["verdict"] == TIER_SUPPORTS
    broken = evaluate(normalize_brief({**base, "bodies": 2}), metrics)
    assert broken["verdict"] == TIER_FAIL  # a real error comes first
    r = evaluate(normalize_brief({**base, "supports_allowed": False}), metrics)
    assert r["verdict"] == TIER_FAIL
    assert "SUP-002" in _ids(r)
    allowed = normalize_brief({"use_case": "household", "material": "pla", "supports_allowed": True})
    r2 = evaluate(allowed, metrics)
    assert "SUP-001" in _ids(r2)
    assert r2["verdict"] == TIER_CAUTION  # approved, but not sliced yet


def test_approved_supports_are_ready_after_a_clean_slice(fixtures):
    metrics = _metrics(fixtures, "overhang_t")
    raw = {"use_case": "household", "material": "pla", "supports_allowed": True}
    sl = {"backend": "orcaslicer", "failed": False, "warnings": [], "total_g": 9.0, "time_min": 30.0, "supports_enabled": True}
    r = evaluate(normalize_brief(raw), metrics, slice_result=sl)
    assert r["verdict"] == TIER_READY, r["findings"]
    assert _ids(r)["SUP-001"]["severity"] == "info"
    assert evaluate(normalize_brief({**raw, "cosmetic_priority": "high"}), metrics, slice_result=sl)["verdict"] == TIER_CAUTION
    assert evaluate(normalize_brief({**raw, "safety_category": "food"}), metrics, slice_result=sl)["verdict"] == TIER_CAUTION
    missing = evaluate(normalize_brief(raw), metrics, slice_result={**sl, "supports_enabled": False})
    assert missing["verdict"] == TIER_CAUTION  # the print file does not contain them


def test_thin_wall_fails(fixtures):
    brief = normalize_brief({"use_case": "household", "material": "pla"})
    r = evaluate(brief, _metrics(fixtures, "thin_wall"))
    assert r["verdict"] == TIER_FAIL
    assert "WALL-002" in _ids(r)


def test_floating_and_big_fail(fixtures):
    brief = normalize_brief({"use_case": "household", "material": "pla", "bed_mm": [220, 220, 250]})
    r = evaluate(brief, _metrics(fixtures, "floating", bed_mm=[220, 220, 250]))
    assert r["verdict"] == TIER_FAIL
    assert "MESH-003" in _ids(r)
    r2 = evaluate(brief, _metrics(fixtures, "big", bed_mm=[220, 220, 250]))
    assert r2["verdict"] == TIER_FAIL
    assert "BED-002" in _ids(r2)


def test_multi_body_declared_and_undeclared(fixtures):
    metrics = _metrics(fixtures, "multi")
    undeclared = normalize_brief({"use_case": "household", "material": "pla"})
    r = evaluate(undeclared, metrics)
    assert "MESH-004" in _ids(r)
    assert r["verdict"] == TIER_CAUTION
    declared = normalize_brief({"use_case": "household", "material": "pla", "bodies": 2})
    r2 = evaluate(declared, metrics)
    assert "MESH-004" not in _ids(r2)
    assert "MESH-005" not in _ids(r2)
    wrong = normalize_brief({"use_case": "household", "material": "pla", "bodies": 3})
    r3 = evaluate(wrong, metrics)
    assert r3["verdict"] == TIER_FAIL
    assert "MESH-005" in _ids(r3)


def test_safety_gate_caps_and_never_ready(fixtures):
    metrics = _metrics(fixtures, "cube")
    food = normalize_brief({"use_case": "food-contact", "material": "petg"})
    sl = {"backend": "bambu-studio", "failed": False, "warnings": [], "total_g": 4.0, "time_min": 9.0, "supports_enabled": False}
    r = evaluate(food, metrics, slice_result=sl)
    assert r["safety_gate"] is True
    assert r["verdict"] == TIER_CAUTION
    assert any(f["severity"] == "gate" for f in r["findings"])
    # explicit safety category on a normal use case also gates
    child = normalize_brief({"use_case": "household", "material": "pla", "safety_category": "overhead"})
    r2 = evaluate(child, metrics)
    assert r2["safety_gate"] is True
    assert r2["verdict"] == TIER_CAUTION


def test_material_environment_rules(fixtures):
    metrics = _metrics(fixtures, "cube")
    outdoor_pla = normalize_brief({"use_case": "outdoor", "material": "pla"})
    r = evaluate(outdoor_pla, metrics)
    assert r["verdict"] == TIER_FAIL
    assert "MAT-002" in _ids(r)
    hot_petg = normalize_brief({"use_case": "household", "material": "petg", "max_service_temp_c": 85})
    r2 = evaluate(hot_petg, metrics)
    assert "MAT-003" in _ids(r2)
    near = normalize_brief({"use_case": "household", "material": "petg", "max_service_temp_c": 65})
    r3 = evaluate(near, metrics)
    assert "MAT-004" in _ids(r3)
    brittle = normalize_brief({"use_case": "dirty-workshop", "material": "pla"})
    r4 = evaluate(brittle, metrics)
    assert "MAT-005" in _ids(r4)
    assert "MAT-001" in _ids(r4)


def test_environment_heat_wet_chemical_rules(fixtures):
    metrics = _metrics(fixtures, "cube")
    dish = normalize_brief({"use_case": "household", "material": "pla", "environment": "dishwasher"})
    r = evaluate(dish, metrics)
    assert "MAT-003" in _ids(r)
    assert r["verdict"] == TIER_FAIL
    hot_assumed = normalize_brief({"use_case": "household", "material": "petg", "environment": "hot"})
    r2 = evaluate(hot_assumed, metrics)
    assert "MAT-004" in _ids(r2) or "MAT-003" in _ids(r2)
    wet = normalize_brief({"use_case": "household", "material": "pla", "environment": "wet"})
    r3 = evaluate(wet, metrics)
    assert "MAT-006" in _ids(r3)
    chem = normalize_brief({"use_case": "household", "material": "pla", "environment": "chemical"})
    r4 = evaluate(chem, metrics)
    assert "MAT-007" in _ids(r4)


def test_auto_material_recommendation(fixtures):
    brief = normalize_brief({"use_case": "dirty"})
    r = evaluate(brief, _metrics(fixtures, "cube"))
    assert r["material"] == "petg"
    assert r["material_auto_selected"] is True
    assert "MAT-000" in _ids(r)
    assert r["verdict"] == TIER_PASS


def test_load_direction_rules(fixtures):
    metrics = _metrics(fixtures, "cube")
    zload = normalize_brief({"use_case": "mechanical-load", "material": "petg", "load": "static", "load_direction": "z"})
    r = evaluate(zload, metrics)
    assert "LOAD-001" in _ids(r)
    assert r["verdict"] == TIER_CAUTION
    unknown = normalize_brief({"use_case": "mechanical-load", "material": "petg", "load": "impact"})
    r2 = evaluate(unknown, metrics)
    assert "LOAD-002" in _ids(r2)


def test_fit_clearances(fixtures):
    metrics = _metrics(fixtures, "cube")
    tight = normalize_brief({"use_case": "household", "material": "pla", "clearances": [{"name": "lid", "kind": "sliding", "measured_mm": 0.05}]})
    r = evaluate(tight, metrics)
    assert r["verdict"] == TIER_FAIL
    assert "FIT-0" in _ids(r)
    loose = normalize_brief({"use_case": "household", "material": "pla", "clearances": [{"name": "lid", "kind": "snug", "measured_mm": 0.4}]})
    r2 = evaluate(loose, metrics)
    assert "FIT-0" in _ids(r2)
    assert r2["verdict"] == TIER_CAUTION
    unmeasured = normalize_brief({"use_case": "household", "material": "pla", "clearances": [{"name": "lid", "kind": "snug"}]})
    r3 = evaluate(unmeasured, metrics)
    assert "FIT-0" in _ids(r3)
    assert r3["coupon"]["recommended"] is True


def test_budget_heuristic_vs_sliced(fixtures):
    metrics = _metrics(fixtures, "cube")
    tight = normalize_brief({"use_case": "household", "material": "pla", "max_material_g": 1.0})
    r = evaluate(tight, metrics)
    assert "BUD-001" in _ids(r)
    assert _ids(r)["BUD-001"]["severity"] == "warning"
    assert r["verdict"] == TIER_CAUTION
    sl = {"backend": "bambu-studio", "failed": False, "warnings": [], "total_g": 4.1, "time_min": 9.0, "supports_enabled": False}
    r2 = evaluate(tight, metrics, slice_result=sl)
    assert _ids(r2)["BUD-001"]["severity"] == "error"
    assert r2["verdict"] == TIER_FAIL
    ok = normalize_brief({"use_case": "household", "material": "pla", "max_material_g": 10.0, "max_time_min": 30})
    r3 = evaluate(ok, metrics, slice_result=sl)
    assert r3["verdict"] == TIER_READY


def test_material_estimate_reasonable():
    metrics = {
        "volume_mm3": 8000.0,
        "surface_area_mm2": 2400.0,
        "overhang": {"estimated_support_volume_mm3": 0.0},
    }
    est = estimate_material(metrics, "pla", nozzle_mm=0.4, perimeters=2, infill_pct=20)
    # 20 mm cube, 2 walls, 20% infill ~ 3.0-3.4 cm3 ~ 3.7-4.2 g
    assert 3.4 <= est["total_g"] <= 4.6
    assert est["method"] == "heuristic"
    assert est["settings_used"]["perimeters"] == 2
    est2 = estimate_material(
        metrics, "pla", nozzle_mm=0.4, perimeters=2, infill_pct=20, quantity=3,
        coupon_requested=True, coupon_g=6.5, coupon_time_min=7.0,
    )
    assert est2["coupon_g"] == 6.5
    assert est2["total_g"] == pytest.approx(est["total_g"] * 3 + 6.5, abs=0.2)
    assert est2["time_min"] == pytest.approx(est["time_min"] * 3 + 7.0, abs=0.3)


def test_savings_tips_include_support_and_orientation(fixtures):
    metrics = _metrics(fixtures, "overhang_t")
    brief = normalize_brief({"use_case": "household", "material": "pla", "supports_allowed": True})
    r = evaluate(brief, metrics)
    tips = " ".join(r["material_report"]["savings_tips"])
    assert "Supports are estimated" in tips or "Orientation candidate" in tips


def test_pieces_together_take_the_worst_verdict():
    from threedps.report import combine_pieces

    def piece(verdict):
        estimated = {"total_g": 1.0, "time_min": 1.0}
        return {"verdict": verdict, "material_report": {"estimated": estimated, "budget": {"material_cost_per_g": None}}}

    def worst(*verdicts):
        return combine_pieces([piece(v) for v in verdicts], {})["verdict"]

    assert worst(TIER_READY, TIER_SUPPORTS, TIER_CAUTION) == TIER_SUPPORTS
    assert worst(TIER_SUPPORTS, TIER_FAIL) == TIER_FAIL
