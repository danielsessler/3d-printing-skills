"""Holes and pockets for bought hardware: screws, nuts, heat-set inserts, bearings, magnets."""

from __future__ import annotations

import copy
import json
import math
from functools import lru_cache
from importlib import resources
from typing import Any

SCREW_USES = ("clear", "pilot", "insert")


@lru_cache(maxsize=1)
def _raw() -> dict[str, Any]:
    return json.loads(resources.files("threedps").joinpath("data/hardware.json").read_text(encoding="utf-8"))


def hardware() -> dict[str, Any]:
    return copy.deepcopy(_raw())


def _lookup(table: str, name: Any) -> dict[str, Any]:
    entries = _raw()[table]
    key = str(name).strip().upper()
    if key not in entries:
        raise ValueError(f"Unknown {table[:-1]} {name!r}. Known: {', '.join(entries)}; measure anything else")
    return dict(entries[key])


def screw(size: str) -> dict[str, Any]:
    """Sizes of a metric screw, its nut and its insert, such as screw('M3')['counterbore']."""
    return _lookup("screws", size)


def bearing(name: str | int) -> dict[str, Any]:
    """Nominal bore, outer diameter and width of a ball bearing, such as bearing(608)."""
    return _lookup("bearings", name)


def screw_hole_diameter(size: str, use: str = "clear", *, horizontal: bool = False) -> float:
    """Hole to model: clear (the screw passes), pilot (it cuts into the plastic), insert (heat-set)."""
    entry = screw(size)
    if use not in SCREW_USES:
        raise ValueError(f"use must be one of {', '.join(SCREW_USES)}, got {use!r}")
    diameter = entry["insert_hole" if use == "insert" else use]
    if diameter is None:
        raise ValueError(f"No usual insert hole for {size}; take it from the insert's datasheet")
    return round(diameter + (_raw()["allowances_mm"]["pilot_horizontal"] if use == "pilot" and horizontal else 0.0), 2)


def bearing_seat_diameter(outer_mm: float, *, removable: bool = False) -> float:
    """Hole for a bearing of this measured outer diameter: pushed in by hand, or removable."""
    return round(float(outer_mm) + _raw()["allowances_mm"]["bearing_removable" if removable else "bearing_press"], 2)


def magnet_hole_diameter(magnet_mm: float, material: str | None = None) -> float:
    """Hole for a magnet of this measured diameter."""
    return round(float(magnet_mm) + _raw()["allowances_mm"]["magnet"] + 2 * fit_adjustment_mm(material), 2)


def small_hole_extra_mm(diameter: float) -> float:
    """What to add to a vertical hole under 3 mm, because it prints clearly smaller."""
    allowances = _raw()["allowances_mm"]
    if diameter <= 2.0:
        return allowances["small_hole_under_2"]
    return allowances["small_hole_under_3"] if diameter < 3.0 else 0.0


def nut_across_flats(size: str) -> float:
    return round(screw(size)["nut_af"] + _raw()["allowances_mm"]["nut_across_flats"], 2)


def nut_pocket_depth(size: str) -> float:
    return round(screw(size)["nut_h"] + _raw()["allowances_mm"]["nut_depth"], 2)


def fit_adjustment_mm(material: str | None) -> float:
    """Extra gap per side that a material needs compared with PLA."""
    return float(_raw()["fit_adjustment_mm"].get(str(material or "").lower(), 0.0))


def hex_corner_diameter(across_flats: float) -> float:
    return across_flats * 2.0 / math.sqrt(3.0)


def render_hardware(name: str | None = None) -> str:
    """Table for one item or for everything."""
    data = _raw()
    wanted = None if name is None else str(name).strip().upper()
    if wanted is not None and wanted not in data["screws"] and wanted not in data["bearings"]:
        raise ValueError(f"Unknown hardware {name!r}. Known: {', '.join([*data['screws'], *data['bearings']])}")
    lines = []
    for size, s in data["screws"].items():
        if wanted in (None, size):
            insert = f"insert hole {s['insert_hole']:g} × {s['insert_length'] + data['allowances_mm']['insert_depth']:g} deep" if s["insert_hole"] else "insert hole: see datasheet"
            lines.append(
                f"{size}: clear {s['clear']:g} · pilot {s['pilot']:g} (lying {screw_hole_diameter(size, 'pilot', horizontal=True):g}) · "
                f"head {s['head_d']:g} × {s['head_h']:g}, counterbore {s['counterbore']:g} · "
                f"nut pocket {nut_across_flats(size):g} across flats × {nut_pocket_depth(size):g} deep · {insert} [{s['confidence']} confidence]"
            )
    for number, b in data["bearings"].items():
        if wanted in (None, number):
            lines.append(
                f"{number}: bore {b['bore']:g}, outer {b['outer']:g}, width {b['width']:g} · "
                f"seat {bearing_seat_diameter(b['outer']):g} pushed in by hand, {bearing_seat_diameter(b['outer'], removable=True):g} removable"
            )
    return "\n".join([*lines, data["disclaimer"]])
