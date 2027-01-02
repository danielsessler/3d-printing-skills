import json
import re
from pathlib import Path

import numpy as np
import pytest
import trimesh
from PIL import Image

from conftest import write_box_stl
from threedps import timeline
from threedps.cli import main
from threedps.draft import Idea, Mark, _cut_tile, _directions, _draw_marks, draw_draft, draw_ideas
from threedps.helpers import box, cylinder, tube
from threedps.preview import _basis

UP = np.array([0.0, 0.0, 1.0])


def _scene(page):
    return json.loads(re.search(r"const scene = (\{.*\});", Path(page).read_text()).group(1))


def test_ideas_are_drawn_side_by_side_alone_and_in_use(tmp_path):
    cup, plate = tube(40, 36, 30), box(40, 40, 3, centered_xy=True)
    alone = draw_ideas(tmp_path / "a", [Idea("Cup", cup), Idea("Plate", plate)])
    used = draw_ideas(tmp_path / "b", [Idea("Cup", cup, "Holds it upright.", {"can": cylinder(33, 60)}), Idea("Plate", plate)])
    assert Path(alone["jpg"]).name == "ideas.jpg"
    small, tall = Image.open(alone["jpg"]), Image.open(used["jpg"])
    assert small.width == tall.width and tall.height > small.height + 300


@pytest.mark.parametrize("count", [1, 5])
def test_four_ideas_are_the_limit_and_one_needs_no_comparison(tmp_path, count):
    with pytest.raises(ValueError, match="2 to 4 ideas"):
        draw_ideas(tmp_path, [Idea("x", box(5, 5, 5))] * count)
    assert not list(tmp_path.glob("*.jpg"))


def test_draft_shows_surroundings_cut_and_3d_view(tmp_path):
    result = draw_draft(
        tmp_path,
        tube(40, 36, 30),
        title="Größe <b>",
        around={"can </script>": cylinder(33, 60)},
        cut=("x", 0),
        marks=[Mark((0, 18, 0), (0, 18, 30), "height", guess=True)],
        front="+y",
    )
    page = Path(result["html"]).read_text()
    assert "DRAFT — NOT VERIFIED" in page and "Größe &lt;b&gt;" in page and "<b>" not in page
    assert page.count("</script>") == 1
    scene = _scene(result["html"])
    assert [i["name"] for i in scene["items"]] == ["Printed part", "can </script>"]
    assert scene["cut"]["axis"] == 0
    # Nothing is loaded from the internet.
    assert "http" not in page
    assert sorted(p.name for p in tmp_path.iterdir()) == ["draft.html", "draft.jpg"]


def test_draft_without_3d_view_removes_an_old_one(tmp_path):
    draw_draft(tmp_path, box(5, 5, 5))
    assert draw_draft(tmp_path, box(5, 5, 5), view_3d=False)["html"] is None
    assert not (tmp_path / "draft.html").exists()


@pytest.mark.parametrize("front,right_of_picture", [("-y", (1, 0, 0)), ("+y", (-1, 0, 0)), ("-x", (0, -1, 0)), ("+x", (0, 1, 0))])
def test_front_view_is_not_mirrored(front, right_of_picture):
    direction = _directions(front)["front, from above"]
    right, _, towards = _basis(direction, UP)
    ahead = np.zeros(3)
    ahead["xy".index(front[1])] = -1 if front[0] == "-" else 1
    assert towards @ ahead > 0.5
    assert right @ np.array(right_of_picture) > 0.5


def test_cut_shows_walls_and_the_empty_inside():
    size = 400
    tile, place = _cut_tile(trimesh.creation.annulus(18, 20, 30), [], ("x", 0), "-y", size)

    def color(y, z):
        return tile.getpixel(tuple(int(v) for v in place((0, y, z))))

    assert np.allclose(color(19, 0), (240, 120, 40), atol=12)
    assert np.allclose(color(-19, 0), (240, 120, 40), atol=12)
    assert min(color(0, 0)) > 240
    with pytest.raises(ValueError, match="misses the part"):
        _cut_tile(trimesh.creation.box((10, 10, 10)), [], ("x", 9), "-y", size)


def test_marks_measure_themselves_and_flag_guesses():
    assert Mark((0, 0, 0), (0, 0, 5), "catch", guess=True).label == "5.0 mm catch (guess)"
    assert Mark((0, 0, 0), (3, 4, 0)).label == "5.0 mm"
    tile = Image.new("RGB", (300, 300), "white")
    # Zero length must not divide by zero.
    _draw_marks(tile, [Mark((1, 1, 1), (1, 1, 1), "point")], lambda p: (150, 150))


def test_pictures_stay_readable_without_a_system_font(monkeypatch, tmp_path):
    monkeypatch.setattr(timeline, "_SYSTEM_FONTS", ())
    timeline._system_font.cache_clear()
    timeline._font.cache_clear()
    try:
        assert timeline._plain("Größe é – 5 × 3") == "Grosse e - 5 x 3"
        draw_draft(tmp_path, box(5, 5, 5), title="Größe")
    finally:
        timeline._system_font.cache_clear()
        timeline._font.cache_clear()


def test_preview_command_compares_files_and_checks_its_input(tmp_path, capsys):
    a, b = (write_box_stl(tmp_path / f"{n}.stl", 0, 0, 0, 20, 10, h) for n, h in (("low", 5), ("high", 30)))
    assert main(["preview", str(a), str(b), "--label", "Low", "--label", "High", "--with", f"block={b}", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["jpg"].endswith("3dps-output/ideas/ideas.jpg")
    assert main(["preview", str(a), "--cut", "x=5", "--front", "+y"]) == 0
    assert main(["preview", str(a), str(b), "--label", "Low"]) == 2
    assert main(["preview", str(a), "--cut", "x=50"]) == 2
    assert main(["preview", str(a), "--with", "gone.stl"]) == 2
    assert main(["preview", str(a), "--cut", "sideways"]) == 2


def _skill_examples():
    text = (Path(__file__).parents[1] / "skills" / "make-stl" / "SKILL.md").read_text()
    return [block for block in re.findall(r"```python\n(.*?)```", text, re.S) if "threedps.draft" in block]


@pytest.mark.parametrize("example", _skill_examples(), ids=["ideas", "draft"])
def test_examples_in_the_skill_run_as_written(example, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    exec(compile(example.replace("<slug>", "demo"), "SKILL.md", "exec"), {})
    assert list((tmp_path / "print-jobs" / "demo" / "draft" / "3dps-output").glob("*.jpg"))


def test_view_from_below_shows_what_a_desk_hides(tmp_path):
    desk = {"desk": box(200, 200, 25, centered_xy=True)}
    hook = trimesh.creation.box((30, 30, 30), transform=trimesh.transformations.translation_matrix((0, 0, -15)))

    def orange(**options):
        draw_draft(tmp_path, hook, around=desk, view_3d=False, **options)
        tile = np.asarray(Image.open(tmp_path / "draft.jpg").crop((16, 62, 508, 554))).astype(int)
        return int(((tile[..., 0] - tile[..., 2]) > 80).sum())

    assert orange() == 0
    assert orange(below=True) > 1000


def test_marks_can_reach_beyond_the_part(tmp_path):
    far = Mark((0, 0, 0), (0, 0, 200), "hangs down", in_use=True)
    assert draw_draft(tmp_path, box(20, 20, 20), around={"cable": cylinder(5, 200)}, cut=("x", 10), marks=[far])["jpg"]
    picture = np.asarray(Image.open(tmp_path / "draft.jpg").crop((16, 62, 508, 554))).astype(int)
    rows = np.where(((picture[..., 2] - picture[..., 0]) > 60).any(axis=1))[0]
    # Both ends of the line are inside the picture.
    assert rows.min() > 5 and rows.max() < 487 and np.ptp(rows) > 300
    with pytest.raises(ValueError, match="in_use"):
        draw_draft(tmp_path, box(20, 20, 20), marks=[far])
