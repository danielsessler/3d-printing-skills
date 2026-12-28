import numpy as np
import pytest

from threedps.mesh import analyze_mesh, load_mesh


def test_cube_clean(fixtures):
    m = load_mesh(fixtures["cube"])
    a = analyze_mesh(m, bed_mm=[220, 220, 250])
    assert a["watertight"] is True
    assert a["winding_consistent"] is True
    assert a["body_count"] == 1
    assert a["floating_components"] == 0
    assert a["extents_mm"] == [20.0, 20.0, 20.0]
    assert a["volume_mm3"] == pytest.approx(8000.0, abs=0.1)
    assert a["overhang"]["area_mm2"] == 0.0
    assert a["fits_bed_current"] is True
    assert a["seated_at_z0"] is True
    assert a["bed_contact_area_mm2"] == pytest.approx(400.0, abs=0.1)
    assert a["thin_walls"]["samples"] > 0
    assert a["thin_walls"]["thin_samples"] == 0


def test_missing_face_not_watertight(fixtures):
    m = load_mesh(fixtures["missing_face"])
    a = analyze_mesh(m)
    assert a["watertight"] is False


def test_flipped_face_detected(fixtures):
    m = load_mesh(fixtures["flipped"])
    a = analyze_mesh(m)
    assert a["winding_consistent"] is False
    assert a["winding_warning"] is True


def test_thin_wall_and_spots(fixtures):
    m = load_mesh(fixtures["thin_wall"])
    a = analyze_mesh(m, min_wall_mm=1.2, nozzle_mm=0.4)
    thin = a["thin_walls"]
    assert thin["method"] == "ray_cast_inward"
    assert thin["samples"] > 0
    assert thin["min_mm"] == pytest.approx(0.4, abs=0.05)
    assert thin["thin_fraction"] > 0.2
    assert thin["spots"] and thin["spots"][0]["thickness_mm"] == pytest.approx(0.4, abs=0.05)


def test_overhang_t_measured_and_orientation_suggested(fixtures):
    m = load_mesh(fixtures["overhang_t"])
    a = analyze_mesh(m, overhang_limit_deg=45)
    assert a["overhang"]["area_mm2"] > 100
    assert a["overhang"]["worst_angle_deg"] > 80
    assert a["overhang"]["spots"]
    assert a["overhang"]["estimated_support_volume_mm3"] > 0
    # Laying it down removes overhang area in some candidate orientation
    assert any(c["overhang_area_mm2"] < a["overhang"]["area_mm2"] for c in a["orientation_candidates"])


def test_floating_and_multi_bodies(fixtures):
    a = analyze_mesh(load_mesh(fixtures["floating"]))
    assert a["body_count"] == 2
    assert a["floating_components"] == 1
    assert a["bed_contact_area_mm2"] > 0
    a2 = analyze_mesh(load_mesh(fixtures["multi"]))
    assert a2["body_count"] == 2
    assert a2["floating_components"] == 0


def test_bed_fit_and_rotation(fixtures):
    a = analyze_mesh(load_mesh(fixtures["big"]), bed_mm=[220, 220, 250])
    assert a["fits_bed_current"] is False
    assert a["fits_bed_if_xy_swapped"] is False


def test_bed_fit_xy_swap():
    import trimesh

    m = trimesh.creation.box(extents=(230, 190, 50))
    m.apply_translation([115, 95, 25])
    a = analyze_mesh(m, bed_mm=[200, 250, 250])
    assert a["fits_bed_current"] is False
    assert a["fits_bed_if_xy_swapped"] is True


def test_units_implausible_small():
    import trimesh

    m = trimesh.creation.box(extents=(0.5, 0.5, 1.0))
    a = analyze_mesh(m)
    assert a["units_plausible"] is False
