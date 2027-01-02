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
from threedps.draft import Idea, Mark, _colors, _cut_tile, _pieces, _directions, _draw_marks, _legend, draw_draft, draw_ideas
from threedps.helpers import at, box, cylinder, export_part, prism, tube, vase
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
    assert [i["name"] for i in scene["items"]] == ["printed", "can </script>"]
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
    size, ring = 400, trimesh.creation.annulus(18, 20, 30)
    tile, place = _cut_tile(ring, _pieces(ring), ("x", 0), "-y", size)

    def color(y, z):
        return tile.getpixel(tuple(int(v) for v in place((0, y, z))))

    assert np.allclose(color(19, 0), (240, 120, 40), atol=12)
    assert np.allclose(color(-19, 0), (240, 120, 40), atol=12)
    # The far wall shows through the empty inside, but only faintly; beside the part there is nothing.
    assert 170 < min(color(0, 0)) < 240 and min(color(26, 0)) > 240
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
def test_examples_in_the_skill_run_as_written(example, tmp_path, capsys):
    exec(compile(example, "SKILL.md", "exec"), {"__file__": str(tmp_path / "ideas.py")})
    assert list((tmp_path / "3dps-output").glob("*.jpg"))
    assert "'warnings': []" in capsys.readouterr().out


def test_view_from_below_shows_what_a_desk_hides(tmp_path):
    desk = {"desk": box(200, 200, 25, centered_xy=True)}
    hook = trimesh.creation.box((30, 30, 30), transform=trimesh.transformations.translation_matrix((0, 0, -15)))

    def orange(**options):
        draw_draft(tmp_path, hook, around=desk, view_3d=False, **options)
        tile = np.asarray(Image.open(tmp_path / "draft.jpg").crop((16, 82, 508, 574))).astype(int)
        return int(((tile[..., 0] - tile[..., 2]) > 80).sum())

    assert orange() == 0
    assert orange(view="below") > 1000
    with pytest.raises(ValueError, match="view must be"):
        orange(view="sideways")


def test_marks_can_reach_beyond_the_part(tmp_path):
    far = Mark((0, 0, 0), (0, 0, 200), "hangs down", in_use=True)
    assert draw_draft(tmp_path, box(20, 20, 20), around={"cable": cylinder(5, 200)}, cut=("x", 10), marks=[far])["jpg"]
    picture = np.asarray(Image.open(tmp_path / "draft.jpg").crop((16, 82, 508, 574))).astype(int)
    rows = np.where(((picture[..., 2] - picture[..., 0]) > 60).any(axis=1))[0]
    # Both ends of the line are inside the picture.
    assert rows.min() > 5 and rows.max() < 487 and np.ptp(rows) > 300
    with pytest.raises(ValueError, match="in_use"):
        draw_draft(tmp_path, box(20, 20, 20), marks=[far])


def test_ideas_that_differ_inside_can_be_shown_whole_and_cut_open(tmp_path):
    knob = cylinder(30, 18)
    ideas = [Idea("Solid", knob), Idea("Bored", knob - cylinder(6, 12), cut=("x", 0), around={"pin": cylinder(6, 20)})]
    picture = Image.open(draw_ideas(tmp_path, ideas)["jpg"])
    assert picture.height > 3 * 340
    with pytest.raises(ValueError, match="misses the part"):
        draw_ideas(tmp_path, [Idea("a", knob), Idea("b", knob, cut=("x", 40))])


def test_things_keep_their_colour_and_bought_ones_stand_out():
    colors = _colors([""], ["board"], ["desk", "screen", "desk", "keyboard"])
    assert len(set(colors.values())) == 5
    assert colors == _colors(["", ""], ["board", "board"], ["desk", "screen", "keyboard"])
    del colors[""]
    entries = [(c, n) for n, c in colors.items()]
    assert [text for _, _, text in _legend([*entries, *entries], 2000)[0]] == ["board", "desk", "screen", "keyboard"]
    assert len(_legend(entries, 90)) > 1


def test_pieces_are_named_and_overlaps_reported(tmp_path):
    cup, lid = tube(40, 36, 30) + cylinder(40, 2), cylinder(40, 3)
    far = at(lid, 0, 0, 30)
    good = draw_draft(tmp_path, {"cup": cup, "lid": far}, around={"can": at(cylinder(30, 60), 0, 0, 2)})
    assert good["warnings"] == ["lid and can overlap by 2.1 cm³"]
    assert [i["name"] for i in _scene(good["html"])["items"]] == ["cup (printed)", "lid (printed)", "can"]
    ideas = draw_ideas(tmp_path, [Idea("a", cup), Idea("b", cup, around={"rod": cylinder(38, 60)})])
    assert len(ideas["warnings"]) == 1 and ideas["warnings"][0].startswith("B: the part and rod overlap")


@pytest.mark.parametrize("axis,size", [("x", (30, 10, 20)), ("y", (10, 30, 20)), ("z", (10, 20, 30))])
def test_prism_keeps_its_outline_where_it_was_drawn(axis, size):
    wedge = prism([(5, 1), (15, 1), (5, 21)], 30, axis=axis)
    bounds = wedge.bounding_box()
    assert np.allclose((bounds.size.X, bounds.size.Y, bounds.size.Z), size)
    assert wedge.volume == pytest.approx(10 * 20 / 2 * 30)
    assert bounds.min.X == pytest.approx({"x": 0, "y": 5, "z": 5}[axis])
    assert isinstance((wedge + box(1, 1, 1)).volume, float)


def test_vase_is_a_closed_solid_that_combines_and_exports(tmp_path):
    pleated = vase(lambda angle, z: 40 + 2 * np.cos(np.radians(12 * angle + 2 * z)), 60, wall=2, floor=3, inside=70)
    assert pleated.is_volume and np.allclose(pleated.bounds[:, 2], (0, 60))
    plain = vase(lambda angle, z: 40, 60, wall=2, floor=3)
    assert plain.volume == pytest.approx(np.pi * (40**2 * 60 - 38**2 * 57), rel=0.01)
    joined = plain.union(at(vase(lambda angle, z: 10, 20), 45, 0, 0))
    assert joined.is_volume and joined.volume > plain.volume
    out = export_part(at(joined, 5, 5, 5), tmp_path / "pot.stl")
    assert np.allclose(trimesh.load(out).bounds[0], 0)
    with pytest.raises(ValueError, match="too small"):
        vase(lambda angle, z: 30, 60, inside=59)
    with pytest.raises(ValueError, match="only be exported as STL"):
        export_part(plain, tmp_path / "pot.step")


def test_printed_colour_can_be_chosen(tmp_path):
    draw_draft(tmp_path, {"pot": box(20, 20, 20), "lid": at(box(20, 20, 2), 0, 0, 20)}, color="white")
    first, second = (i["color"] for i in _scene(tmp_path / "draft.html")["items"])
    assert min(first) > 0.9 and first != second
    with pytest.raises(ValueError):
        draw_draft(tmp_path, box(5, 5, 5), color="banana")


def test_wide_low_parts_get_a_wide_cut_picture(tmp_path):
    shelf, post = box(400, 150, 40), box(30, 30, 60)
    for part, around in ((shelf, None), (shelf, {"box": at(box(50, 50, 50), 0, 0, 40)}), (post, None)):
        draw_draft(tmp_path, part, around=around, cut=("y", 15), view_3d=False)
        picture = np.asarray(Image.open(tmp_path / "draft.jpg")).astype(int)
        # Widest orange run in any row: the cut of the shelf spans most of the picture.
        widest = ((picture[..., 0] - picture[..., 2]) > 100).sum(axis=1).max()
        assert (widest > 650) == (part is shelf)


def test_edges_behind_a_thin_wall_stay_hidden():
    from threedps.timeline import _draw

    wall = trimesh.creation.box((200, 2, 200))
    rib = trimesh.creation.box((3, 40, 150), transform=trimesh.transformations.translation_matrix((0, 21, 0)))
    both = trimesh.util.concatenate([wall, rib])
    grey = np.full((len(both.faces), 3), 200.0)
    picture = _draw(both, grey, np.array([0.3, -1.0, 0.2]), 0.8, size=240).astype(int)
    alone = _draw(wall, np.full((len(wall.faces), 3), 200.0), np.array([0.3, -1.0, 0.2]), 0.8, size=240).astype(int)
    inside = (slice(70, 170), slice(70, 170))
    assert picture[inside].min() > 120 and alone[inside].min() > 120


def test_finished_part_gets_its_own_picture(tmp_path):
    draw_draft(tmp_path, box(10, 10, 10))
    result = draw_draft(tmp_path, box(10, 10, 10), final=True)
    assert [Path(result[k]).name for k in ("jpg", "html")] == ["final.jpg", "final.html"]
    assert "NOT VERIFIED" not in Path(result["html"]).read_text() and (tmp_path / "draft.jpg").exists()


def test_fit_gauge_is_one_piece_with_countable_rings():
    from threedps.helpers import as_mesh, fit_gauge
    from threedps.mesh import analyze_mesh

    gauge = as_mesh(fit_gauge([cylinder(d, 20) for d in (5.8, 6.0, 6.2)]))
    facts = analyze_mesh(gauge)
    assert facts["watertight"] and facts["body_count"] == 1 and facts["overhang"]["area_mm2"] == 0
    # Ring 3 has the widest hole and three notches, so it is the lightest.
    parts = [gauge.slice_plane((x0, 0, 0), (1, 0, 0), cap=True).slice_plane((x0 + 14.2, 0, 0), (-1, 0, 0), cap=True).volume for x0 in (-7.1, 9.9, 26.9)]
    assert parts[0] > parts[1] > parts[2]


def test_cookbook_recipes_for_shapes_and_test_pieces_work(tmp_path, monkeypatch):
    from threedps.mesh import analyze_mesh, load_mesh

    text = (Path(__file__).parents[1] / "skills/make-stl/references/build123d-cookbook.md").read_text()
    recipes = [b for b in re.findall(r"```python\n(.*?)```", text, re.S) if "vase(" in b or "fit_gauge(" in b]
    assert len(recipes) == 2
    monkeypatch.chdir(tmp_path)
    scope = {"build": lambda: box(100, 100, 100)}
    for recipe in recipes:
        exec(compile("from threedps.helpers import *\n" + recipe, "cookbook", "exec"), scope)
    for name in ("part.stl", "test/test_fit.stl", "test/rings.stl"):
        facts = analyze_mesh(load_mesh(tmp_path / name))
        assert facts["watertight"] and facts["overhang"]["area_mm2"] == 0, name


def test_cable_follows_its_points():
    import math

    from threedps.helpers import as_mesh, cable

    straight = cable([(0, 0, 0), (0, 0, 50)], 4)
    assert straight.volume == pytest.approx(math.pi * 4 * 50, rel=0.01)
    bent = as_mesh(cable([(0, 0, 0), (40, 0, 0), (40, 30, 0), (40, 30, -20)], 4))
    assert bent.is_volume
    assert np.allclose(bent.bounds, [[0, -2, -20], [42, 32, 2]], atol=0.2)
    with pytest.raises(ValueError, match="differ"):
        cable([(0, 0, 0), (0, 0, 0)], 4)


def test_much_smaller_ideas_are_enlarged(tmp_path):
    def orange(column):
        picture = np.asarray(Image.open(tmp_path / "ideas.jpg").crop((16 + column * 352, 100, 356 + column * 352, 500))).astype(int)
        return int(((picture[..., 0] - picture[..., 2]) > 100).sum())

    draw_ideas(tmp_path, [Idea("tiny", box(20, 20, 10)), Idea("big", box(100, 100, 50))])
    assert orange(0) > 0.25 * orange(1)


def test_pieces_keep_their_colour_whatever_their_order(tmp_path):
    body, wheels = box(40, 20, 10), at(cylinder(10, 4), 0, 0, 12)
    chosen = _colors(["body", "wheels"], [], ["hand"], None, {"wheels": "black", "hand": "tan"})
    assert max(chosen["wheels"]) < 90 < max(chosen["hand"])
    draw_draft(tmp_path, {"wheels": wheels, "body": body}, color="red", colors={"wheels": "black"})
    first, second = (i["color"] for i in _scene(tmp_path / "draft.html")["items"])
    assert max(first) < 0.4 and second[0] > 2 * second[1]
    with pytest.raises(ValueError, match="none of: body"):
        draw_draft(tmp_path, {"body": body}, colors={"lid": "red"})


def test_turned_shapes():
    import math

    from threedps.helpers import turned

    cone = turned([(10, 0), (0, 30)])
    assert cone.volume == pytest.approx(math.pi * 100 * 30 / 3, rel=0.01)
    axle = turned([(20, 0), (20, 5), (8, 17), (8, 23), (20, 35), (20, 40)])
    assert np.allclose([axle.bounding_box().size.X, axle.bounding_box().size.Z], (40, 40))
    with pytest.raises(ValueError, match="negative"):
        turned([(-1, 0), (5, 5)])


def test_letter_is_not_doubled_and_bought_things_do_not_count_as_printed_size(tmp_path, monkeypatch):
    from PIL import ImageDraw

    written = []
    original = ImageDraw.ImageDraw.text
    monkeypatch.setattr(ImageDraw.ImageDraw, "text", lambda self, xy, text, *a, **k: (written.append(text), original(self, xy, text, *a, **k))[1])
    ideas = [
        Idea("A  Hook", box(10, 10, 10), bought={"board": box(200, 200, 20)}),
        Idea("B: Cup", box(20, 20, 20)),
        Idea("C-clamp", box(20, 20, 20)),
        Idea("A frame", box(20, 20, 20)),
    ]
    draw_ideas(tmp_path, ideas)
    assert {"A  Hook", "B  Cup", "C  C-clamp", "D  A frame"} <= set(written)
    assert "10 × 10 × 10 mm printed" in written


def test_flat_artwork_with_holes_and_top_view(tmp_path):
    from shapely.geometry import Point

    from threedps.helpers import as_mesh, flat

    ring = Point(0, 0).buffer(20).difference(Point(0, 0).buffer(19))
    two = ring.union(Point(50, 0).buffer(5))
    solid = flat(two, 12)
    assert as_mesh(solid).is_volume and solid.volume == pytest.approx(two.area * 12)
    assert (solid + box(5, 5, 5)).volume > solid.volume
    with pytest.raises(ValueError, match="polygon"):
        flat(Point(0, 0), 5)
    draw_draft(tmp_path, {"cutter": solid}, around={"dough": at(box(60, 60, 5), -30, -30, -5)}, view="top")
    picture = np.asarray(Image.open(tmp_path / "draft.jpg").crop((16, 82, 508, 574))).astype(int)
    hit = ((picture[..., 0] - picture[..., 2]) > 100)
    rows, columns = np.where(hit.any(axis=1))[0], np.where(hit.any(axis=0))[0]
    # Seen from the top the 40 mm ring is as high as it is wide.
    assert np.ptp(columns) / np.ptp(rows) == pytest.approx(75 / 40, rel=0.08)
