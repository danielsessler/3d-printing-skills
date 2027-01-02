"""Shapes that look fine and pass the mesh checks can still fail on the printer."""

import numpy as np
import pytest

from threedps.brief import normalize_brief
from threedps.draft import Idea, draw_ideas
from threedps.helpers import as_mesh, at, box, cylinder, export_part, l_bracket, tube, vase
from threedps.printability import _bodies, describe, judge_layers, layer_profile, rate
from threedps.verify import verify_model

BED = [220.0, 220.0, 250.0]


def cage(bar, height=100, count=12):
    shape = cylinder(80, 3) + at(cylinder(80, 3), 0, 0, height)
    for a in np.radians(np.arange(count) * 360 / count):
        shape += at(cylinder(bar, height + 2), 36 * np.cos(a), 36 * np.sin(a), 0.5)
    return shape


@pytest.mark.parametrize("name,shape", [
    ("cup", tube(70, 64, 80) + cylinder(70, 3)),
    ("bracket", l_bracket(60, 60, 30, 5)),
    ("twisted pot", vase(lambda a, z: 45 + 4 * np.cos(np.radians(6 * (a + z))), 90)),
    ("knob", cylinder(25, 15) - cylinder(6, 12)),
])
def test_ordinary_parts_are_easy(name, shape):
    rating = rate(shape, bed_mm=BED)
    assert rating["level"] == "easy" and rating["reasons"] == [], name
    assert rating["pieces"] == 1 and rating["grams"] > 1


def posts(width, height=80):
    shape = box(100, 100, 3)
    for x, y in ((20, 20), (80, 20), (20, 80), (80, 80)):
        shape += at(cylinder(width, height), x, y, 2)
    return shape


def test_thin_bars_are_hard_and_thick_ones_are_not():
    thin = rate(cage(3), bed_mm=BED)
    assert thin["level"] == "hard" and any("thin sticks" in r or "in the air" in r for r in thin["reasons"])
    level, reasons = judge_layers(layer_profile(as_mesh(posts(3))))
    assert level == 2 and "4 thin sticks" in reasons[0]
    # Lying on its side it needs supports instead, which is better but never easy.
    assert rate(posts(3), bed_mm=BED)["level"] == "needs care"
    assert rate(posts(12), bed_mm=BED)["level"] == "easy"


def test_a_long_bridge_counts_as_hanging():
    def tunnel(span):
        return box(span + 20, 110, 30) - at(box(span, 112, 24), 10, -1, 3)

    # With a printer this low it cannot stand on its end, and upside down it is the same.
    low = [220.0, 220.0, 31.0]
    assert rate(tunnel(12), bed_mm=low)["level"] == "easy"
    long = rate(tunnel(90), bed_mm=low)
    assert long["level"] == "hard" and "supports" in long["reasons"][0]


def test_a_sealed_hollow_is_not_filled_in():
    """The inner surface used to be joined as a second solid, so hollow parts looked solid."""
    shell = box(60, 60, 60) - at(box(50, 50, 50), 5, 5, 5)
    ball = at(box(20, 20, 20), 20, 20, 20)
    assert [b.volume for b in _bodies(as_mesh(shell))] == pytest.approx([91_000])
    # A loose piece inside the hollow stays a piece of its own.
    assert sorted(b.volume for b in _bodies(as_mesh(shell + ball))) == pytest.approx([8_000, 91_000])


def test_many_islands_leave_strings():
    brush = box(100, 100, 3)
    for x in range(7):
        for y in range(7):
            brush += at(cylinder(4, 20), 8 + 14 * x, 8 + 14 * y, 2)
    rating = rate(brush, bed_mm=BED)
    assert rating["level"] == "hard" and any("49" in r for r in rating["reasons"])


def test_a_lying_position_is_found_before_a_part_is_called_hard():
    """A tall thin panel with openings is hard upright and easy lying on its side."""
    panel = box(120, 4, 120)
    for x in range(5):
        panel -= at(box(18, 10, 100), 6 + 22.5 * x, -3, 10)
    assert layer_profile(as_mesh(panel))["slender_ratio"] > 10
    assert rate(panel, bed_mm=BED)["level"] == "easy"


def test_pieces_size_and_bed_are_counted():
    blades = {"blades": [at(box(60, 3, 100), 0, 10 * i, 0) for i in range(20)], "ring": tube(80, 60, 5)}
    rating = rate(blades, bed_mm=BED)
    assert rating["pieces"] == 21 and any("21 pieces" in r for r in rating["reasons"])
    assert "21 pieces" in describe(rating)
    assert "does not fit the bed in one piece" in rate(box(400, 300, 20), bed_mm=BED)["reasons"]


def test_ideas_carry_their_rating(tmp_path):
    result = draw_ideas(tmp_path, [Idea("Cup", tube(70, 64, 80) + cylinder(70, 3)), Idea("Cage", cage(3))])
    assert [result["printing"][k]["level"] for k in "AB"] == ["easy", "hard"]


def test_verify_warns_about_a_valid_part_that_will_probably_fail(tmp_path):
    def found(shape, name):
        part = export_part(shape, tmp_path / f"{name}.stl")
        report = verify_model(part, normalize_brief({"material": "petg"}), {}, out_dir=tmp_path / name, slice_enabled=False)
        return {f["id"]: f["message"] for f in report["findings"] if f["severity"] == "warning"}

    bars = box(80, 80, 3)
    for x in (10, 40, 70):
        bars += at(cylinder(3, 60), x, 40, 2)
    assert "thin sticks" in found(bars, "bars")["PRINT-001"]
    assert "PRINT-001" not in found(box(40, 40, 40), "block")
