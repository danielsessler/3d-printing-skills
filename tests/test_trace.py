"""Outlines traced from synthetic photos with a known camera, light and object."""

from __future__ import annotations

import json
import math

import cv2
import numpy as np
import pytest
from PIL import Image
from shapely.geometry import Polygon

from threedps import trace
from threedps.cli import main
from threedps.helpers import flat, traced

F35 = 50
SIZE = (3000, 4000)


def l_shape(x, y):
    """Not symmetric, so a mirrored result is noticed."""
    return np.array([(0, 0), (30, 0), (30, 18), (12, 18), (12, 90), (0, 90)], float) + (x, y)


def photograph(path, objects, *, camera=(120, 130, 600), tilt=0.04, exif=True, shade=True, paper="a4"):
    """Project the sheet and prisms (polygon, height, colour) like a camera would."""
    page = trace._Page(paper)
    sheet = path.with_suffix(".pdf")
    trace.write_mat(sheet, paper)
    # Draw the same sheet again as pixels; the PDF holds the identical image.
    original = trace._save_pdf
    kept = {}
    trace._save_pdf = lambda pages, p: kept.setdefault("page", pages[0]) and p
    try:
        trace.write_mat(sheet, paper)
    finally:
        trace._save_pdf = original
    mat = cv2.cvtColor(np.asarray(kept["page"].image), cv2.COLOR_RGB2BGR)

    focal = F35 * math.hypot(*SIZE) / 43.27
    k = np.array([[focal, 0, SIZE[0] / 2], [0, focal, SIZE[1] / 2], [0, 0, 1]])
    c, s = math.cos(tilt), math.sin(tilt)
    turn = np.array([[1, 0, 0], [0, c, -s], [0, s, c]]) @ np.diag([1.0, -1.0, -1.0])
    shift = -turn @ np.array(camera, float)

    def project(points, z):
        world = np.column_stack([points, np.full(len(points), z)])
        out = (k @ (turn @ world.T + shift[:, None])).T
        return out[:, :2] / out[:, 2:]

    w, h = trace.PAPERS[paper]
    corners = np.array([(0, h), (w, h), (w, 0), (0, 0)], float)
    px = np.array([(0, 0), (mat.shape[1], 0), (mat.shape[1], mat.shape[0]), (0, mat.shape[0])], np.float32)
    image = cv2.warpPerspective(mat, cv2.getPerspectiveTransform(px, project(corners, 0).astype(np.float32)), SIZE, borderValue=(70, 80, 90), flags=cv2.INTER_AREA)
    for polygon, height, colour in objects:
        if shade:
            shadow = np.zeros(image.shape[:2], np.float32)
            cv2.fillPoly(shadow, [np.round(project(polygon + (3, -3), 0)).astype(np.int32)], 1.0)
            image = (image * (1 - 0.18 * cv2.GaussianBlur(shadow, (0, 0), 15))[..., None]).astype(np.uint8)
        for z in np.linspace(0, height, 25):
            cv2.fillPoly(image, [np.round(project(polygon, z) * 16).astype(np.int32)], colour, cv2.LINE_AA, 4)
    if shade:
        light = np.linspace(1.0, 0.8, SIZE[0])[None, :, None]
        noise = np.random.default_rng(0).normal(0, 3, image.shape)
        image = np.clip(image * light + noise, 0, 255).astype(np.uint8)
    picture = Image.fromarray(cv2.cvtColor(cv2.GaussianBlur(image, (0, 0), 1.2), cv2.COLOR_BGR2RGB))
    tags = Image.Exif()
    if exif:
        tags.get_ifd(0x8769)[0xA405] = F35
    picture.save(path, quality=95, exif=tags)
    return path


def off_by(file, truth):
    """Largest distance between the traced edge and the real one, after laying one on the other."""
    _, found = trace.load_outline(file)
    real = trace._upright(Polygon(truth))
    return min(found.exterior.hausdorff_distance(type(found)(np.array(real.exterior.coords) * sign).exterior) for sign in (1, -1))


def test_outline_is_right_and_not_mirrored(tmp_path):
    photo = photograph(tmp_path / "p.jpg", [(l_shape(40, 120), 12, (40, 40, 45))])
    result = trace.trace_photo(photo, names=["angle piece"], thickness_mm=12)
    assert result["warnings"] == []
    assert result["camera_height_mm"] == pytest.approx(600, rel=0.02)
    item = result["objects"][0]
    assert (item["length_mm"], item["width_mm"]) == (pytest.approx(90, abs=0.5), pytest.approx(30, abs=0.5))
    assert off_by(item["file"], l_shape(0, 0)) < 1.0
    mirrored = l_shape(0, 0) * (-1, 1)
    assert off_by(item["file"], mirrored) > 5


def test_thick_objects_need_their_height(tmp_path):
    photo = photograph(tmp_path / "p.jpg", [(l_shape(40, 120), 25, (40, 40, 45))], camera=(105, 150, 450), exif=False)
    plain = trace.trace_photo(photo)
    assert plain["objects"][0]["length_mm"] > 93
    assert any("No thickness" in w for w in plain["warnings"])
    unknown = trace.trace_photo(photo, thickness_mm=25)
    assert any("how far away" in w for w in unknown["warnings"])
    given = trace.trace_photo(photo, thickness_mm=25, camera_height_mm=450)
    assert given["objects"][0]["length_mm"] == pytest.approx(90, abs=0.8)


def test_several_objects_colours_and_names(tmp_path):
    ring = np.array([(25 * math.cos(a), 25 * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 90, endpoint=False)]) + (60, 90)
    photo = photograph(tmp_path / "p.jpg", [(ring, 3, (60, 60, 200)), (l_shape(130, 150), 3, (165, 160, 160))])
    result = trace.trace_photo(photo, names=["red disc", "grey angle"], thickness_mm=3)
    disc, angle = result["objects"]
    assert disc["name"] == "red disc"
    assert disc["length_mm"] == pytest.approx(50, abs=0.5)
    assert angle["length_mm"] == pytest.approx(90, abs=0.6)
    with pytest.raises(ValueError, match="2 objects were found"):
        trace.trace_photo(photo, names=["one"])


def test_areas_can_be_removed_and_added(tmp_path):
    photo = photograph(tmp_path / "p.jpg", [(l_shape(40, 120), 2, (40, 40, 45)), (l_shape(120, 120), 2, (40, 40, 45))])
    one = trace.trace_photo(photo, thickness_mm=2, remove=[[(110, 110), (170, 110), (170, 220), (110, 220)]])
    assert len(one["objects"]) == 1
    joined = trace.trace_photo(photo, thickness_mm=2, add=[[(45, 122), (125, 122), (125, 134), (45, 134)]])
    assert len(joined["objects"]) == 1


def test_object_at_the_frame_and_missing_marks_are_reported(tmp_path):
    photo = photograph(tmp_path / "p.jpg", [(l_shape(-5, 120), 2, (40, 40, 45))])
    assert any("reaches the frame" in w for w in trace.trace_photo(photo, thickness_mm=2)["warnings"])
    covered = photograph(tmp_path / "q.jpg", [(np.array([(0, 0), (40, 0), (40, 40), (0, 40)], float), 2, (40, 40, 45))])
    with pytest.raises(ValueError, match="3 of the 4"):
        trace.trace_photo(covered)
    empty = photograph(tmp_path / "r.jpg", [])
    with pytest.raises(ValueError, match="No object"):
        trace.trace_photo(empty)


def outline(tmp_path, name="angle", points=None):
    points = l_shape(0, 0) if points is None else points
    path = tmp_path / f"{name}{trace.OUTLINE_SUFFIX}"
    path.write_text(json.dumps({"name": name, "outline_mm": np.asarray(points, float).tolist()}))
    return path


def test_pocket_is_cut_with_the_gap(tmp_path):
    polygon = traced(outline(tmp_path), gap=0.5)
    x0, y0, x1, y1 = polygon.bounds
    assert (x1 - x0, y1 - y0) == (pytest.approx(31), pytest.approx(91))
    assert flat(polygon, 10).volume == pytest.approx(polygon.area * 10, rel=1e-3)


def test_sheets_have_their_true_size(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["trace", "mat", "--paper", "letter"]) == 0
    data = (tmp_path / "3dps-output" / "trace-sheet.pdf").read_bytes()
    box = data.split(b"/MediaBox [")[1].split(b"]")[0].split()
    assert [float(v) for v in box[2:]] == [pytest.approx(612, abs=0.5), pytest.approx(792, abs=0.5)]
    assert (tmp_path / "3dps-output" / ".gitignore").exists()
    assert main(["trace", "sheet", str(outline(tmp_path)), "--gap", "0.5", "--gap", "1.5"]) == 0
    long = outline(tmp_path, "long", np.array([(0, 0), (20, 0), (20, 280), (0, 280)]))
    assert main(["trace", "sheet", str(long)]) == 2
    assert "does not fit" in capsys.readouterr().err


def test_command_reports_and_rejects_bad_input(tmp_path, capsys):
    photo = photograph(tmp_path / "p.jpg", [(l_shape(40, 120), 2, (40, 40, 45))])
    assert main(["trace", "photo", str(photo), "--name", "angle", "--thickness", "2"]) == 0
    assert "angle.outline.json" in capsys.readouterr().out
    assert (tmp_path / "3dps-output" / "p-trace.jpg").exists()
    note = tmp_path / "x.jpg"
    note.write_text("not a picture")
    assert main(["trace", "photo", str(note)]) == 2
    assert main(["trace", "photo", str(tmp_path / "missing.jpg")]) == 2
    assert main(["trace", "photo", str(photo), "--add", "1,2 3"]) == 2
