import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image

from conftest import write_box_stl

from threedps.brief import normalize_brief
from threedps.timeline import HISTORY_NAME, _changed_faces, _load
from threedps.verify import verify_model


def _verify(path, **brief):
    brief = normalize_brief({"use_case": "household", "material": "pla", **brief})
    return verify_model(path, brief, slice_enabled=False, renders=True)


def test_history_keeps_first_and_latest_steps(tmp_path):
    part = tmp_path / "part.stl"
    for height in (30, 28, 26, 24, 22, 20, 20):  # the last run repeats the same version
        write_box_stl(part, 0, 0, 0, 20, 20, height)
        report = _verify(part)
    out = tmp_path / "3dps-output" / "part"
    steps = _load(out / HISTORY_NAME)
    assert [s["step"] for s in steps] == [1, 3, 4, 5, 6]
    # Lowering the box only moves its top: two of twelve triangles.
    changed = steps[-1]["changed"]
    assert changed.sum() == 2
    assert np.all(steps[-1]["mesh"].face_normals[changed][:, 2] > 0.99)
    assert "renders_error" not in report
    assert Image.open(report["renders"]["jpg"]).format == "JPEG"
    svg = ET.parse(report["renders"]["svg"]).getroot()
    text = " ".join(t.text for t in svg.iter("{http://www.w3.org/2000/svg}text"))
    assert "Step 1:" in text and "Step 6 (now):" in text
    for view in ("from above", "from below", "opposite side, from above", "opposite side, from below"):
        assert view in text
    assert len(list(svg.iter("{http://www.w3.org/2000/svg}image"))) == 4 * len(steps)


def test_settings_change_is_a_step_without_changed_surfaces(fixtures):
    _verify(fixtures["cube"], use_case="household")
    report = _verify(fixtures["cube"], use_case="household", efficiency_priority="material")
    steps = _load(fixtures["dir"] / "3dps-output" / "cube" / HISTORY_NAME)
    assert len(steps) == 2 and not steps[1]["changed"].any()
    assert steps[1]["estimated_g"] < steps[0]["estimated_g"]
    assert report["renders"]


def test_broken_mesh_still_gets_a_picture(fixtures):
    report = _verify(fixtures["missing_face"])
    assert report["renders"] and "renders_error" not in report


def test_drawing_failure_keeps_the_verdict(fixtures, monkeypatch):
    import threedps.verify as V

    def boom(*args, **kwargs):
        raise RuntimeError("no canvas")

    monkeypatch.setattr(V, "update_timeline", boom)
    report = _verify(fixtures["cube"])
    assert report["verdict"] == "PASS (static)" and report["renders_error"] == "no canvas"


def test_feature_on_one_side_does_not_mark_untouched_surfaces():
    import trimesh

    def box(extents, corner):
        center = np.array(corner) + np.array(extents) / 2
        return trimesh.creation.box(extents, transform=trimesh.transformations.translation_matrix(center))

    before = box((20, 20, 20), (0, 0, 0))
    after = trimesh.boolean.union([before, box((7, 6, 6), (-6, 7, 7))], engine="manifold")
    after.apply_translation(-after.bounds[0])  # what export does
    centers = after.triangles_center[_changed_faces(after, before)]
    assert len(centers) and np.all(centers[:, 0] < 6)


def test_detailed_models_still_get_a_picture(tmp_path):
    from threedps.helpers import export_part, vase

    part = tmp_path / "pot.stl"
    for bumps in (40, 42):
        pot = vase(lambda a, z: 40 + 0.8 * np.cos(np.radians(bumps * a)) * np.sin(z), 60, layer=0.5, steps=360)
        assert len(pot.faces) > 90_000
        export_part(pot, part)
        report = _verify(part)
        assert report["renders"], report.get("renders_error")
