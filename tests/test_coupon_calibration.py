import json

from threedps import paths as pths
from threedps.coupon import generate_coupon, record_calibration
from threedps.mesh import analyze_mesh, load_mesh


def test_coupon_generation(tmp_path):
    out = tmp_path / "coupon.stl"
    info = generate_coupon(out)
    assert out.exists()
    assert info["watertight"] is True
    assert len(info["clearance_holes"]) == 5
    assert [h["diameter_mm"] for h in info["clearance_holes"]] == [3.0, 3.2, 3.4, 3.6, 4.0]
    assert len(info["wall_tabs"]) == 5
    assert len(info["overhang_fins"]) == 4
    assert [f["angle_deg"] for f in info["overhang_fins"]] == [30.0, 45.0, 60.0, 70.0]
    sidecar = json.loads((tmp_path / "coupon.json").read_text())
    assert sidecar["file"] == info["file"]
    assert sidecar["instructions"]

    mesh = load_mesh(out)
    a = analyze_mesh(mesh, bed_mm=[256, 256, 250], overhang_limit_deg=45)
    assert a["watertight"] is True
    assert a["body_count"] == 2  # plate + loose fit peg
    assert a["floating_components"] == 0
    assert a["overhang"]["area_mm2"] > 0  # intentional overhang test fins


def test_coupon_without_overhangs(tmp_path):
    info = generate_coupon(tmp_path / "coupon_plain.stl", include_overhangs=False)
    assert info["overhang_fins"] == []
    a = analyze_mesh(load_mesh(info["file"]), overhang_limit_deg=45)
    # the intentional 8 mm bridge underside is classified as a bridge, not an overhang
    assert a["overhang"]["area_mm2"] == 0
    assert a["overhang"]["bridges"] and a["overhang"]["bridges"][0]["span_mm"] <= 10


def test_record_calibration_roundtrip():
    cfg = pths.default_config()
    updated = record_calibration(
        cfg,
        clearance_kind="snug",
        measured_mm=0.18,
        shrinkage_pct=0.2,
        max_overhang_deg=50,
        flow_multiplier=0.98,
        notes="PETG test",
        material="petg",
        use_case="household",
    )
    profile = {"clearance_mm": {"snug": 0.18}, "shrinkage_pct": 0.2, "max_overhang_deg": 50, "flow_multiplier": 0.98}
    assert updated["calibration"]["profiles"] == {"petg@0.4": profile}
    assert updated["calibration"]["max_overhang_deg"] is None  # nothing shared with other materials
    assert len(updated["calibration"]["measurements"]) == 1
    assert cfg["calibration"]["clearance_mm"] == {}  # original not mutated
    # save/load through config dir
    p = pths.save_config(updated)
    assert p.exists()
    loaded = pths.load_config()
    assert loaded["calibration"]["profiles"]["petg@0.4"] == profile


def test_calibration_clearance_overrides_fit_range(fixtures):
    from threedps.brief import normalize_brief
    from threedps.mesh import analyze_mesh, load_mesh
    from threedps.rules import evaluate

    cfg = pths.default_config()
    cfg["calibration"]["clearance_mm"]["snug"] = 0.35
    metrics = analyze_mesh(load_mesh(fixtures["cube"]))
    brief = normalize_brief(
        {"use_case": "household", "material": "pla", "clearances": [{"name": "cap", "kind": "snug", "measured_mm": 0.35}]}
    )
    r = evaluate(brief, metrics, config=cfg)
    assert not any(f["id"].startswith("FIT-") for f in r["findings"])

    brief2 = normalize_brief(
        {"use_case": "household", "material": "pla", "clearances": [{"name": "cap", "kind": "snug", "measured_mm": 0.20}]}
    )
    r2 = evaluate(brief2, metrics, config=cfg)
    assert any(f["id"].startswith("FIT-") for f in r2["findings"])
