"""Built-in material and use-case knowledge base."""

from __future__ import annotations

import copy
import json
from functools import lru_cache
from importlib import resources
from typing import Any


@lru_cache(maxsize=1)
def _materials_raw() -> dict[str, Any]:
    text = resources.files("threedps").joinpath("data/materials.json").read_text(encoding="utf-8")
    return json.loads(text)


@lru_cache(maxsize=1)
def _use_cases_raw() -> dict[str, Any]:
    text = resources.files("threedps").joinpath("data/use_cases.json").read_text(encoding="utf-8")
    return json.loads(text)


def materials() -> dict[str, dict[str, Any]]:
    return copy.deepcopy(_materials_raw()["materials"])


def materials_meta() -> dict[str, Any]:
    raw = _materials_raw()
    return {"schema_version": raw.get("schema_version"), "disclaimer": raw.get("disclaimer")}


CUTOUT_SHAPES = ["organic", "hexagon", "circle", "square"]
CUTOUT_SHAPE_ALIASES = {
    "organic": "organic",
    "voronoi": "organic",
    "hexagon": "hexagon",
    "hexagonal": "hexagon",
    "hex": "hexagon",
    "circle": "circle",
    "circular": "circle",
    "round": "circle",
    "square": "square",
    "rect": "square",
    "rectangle": "square",
}


def normalize_cutout_shape(value: str | None) -> str:
    if value is None or (isinstance(value, str) and not value.strip()):
        return "organic"
    if not isinstance(value, str):
        raise ValueError(f"cutout_shape must be a string, got {value!r}")
    key = value.strip().lower()
    if key not in CUTOUT_SHAPE_ALIASES:
        raise ValueError(f"Unknown cutout shape {value!r}. Choose one of: {', '.join(CUTOUT_SHAPES)}")
    return CUTOUT_SHAPE_ALIASES[key]


MATERIAL_ALIASES = {
    "pla": "pla",
    "petg": "petg",
    "abs": "abs",
    "asa": "asa",
    "tpu": "tpu",
    "pa": "pa",
    "nylon": "pa",
    "ny": "pa",
    "pc": "pc",
    "polycarbonate": "pc",
    "auto": None,
    "recommend": None,
    "": None,
}


def normalize_material_key(value: str | None) -> str | None:
    """Resolve a material name/alias to a canonical key (or None for auto/recommend)."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"material must be a string, got {value!r}")
    key = value.strip().lower()
    if key not in MATERIAL_ALIASES:
        valid = ", ".join(sorted(k for k in MATERIAL_ALIASES if k and k not in {"auto", "recommend"}))
        raise ValueError(f"Unknown material {value!r}. Known materials: {valid}")
    return MATERIAL_ALIASES[key]


def material_info(key: str | None) -> dict[str, Any] | None:
    if not isinstance(key, str) or not key.strip():
        return None
    canonical = normalize_material_key(key)
    if canonical is None:
        return None
    found = _materials_raw()["materials"].get(canonical)
    return copy.deepcopy(found) if found is not None else None


def use_cases() -> dict[str, dict[str, Any]]:
    return copy.deepcopy(_use_cases_raw()["presets"])


def resolve_use_case(name: str | None) -> str:
    """Resolve an alias (e.g. 'dirty') to a canonical use-case name."""
    aliases = _use_cases_raw().get("aliases", {})
    presets = _use_cases_raw()["presets"]
    if name is None or (isinstance(name, str) and not name.strip()):
        return "household"
    if not isinstance(name, str):
        raise ValueError(f"Unknown use case {name!r}. Valid use cases: {', '.join(sorted(presets))}")
    key = name.strip().lower()
    resolved = aliases.get(key, key)
    if resolved not in presets:
        valid = ", ".join(sorted(presets))
        raise ValueError(f"Unknown use case {name!r}. Valid use cases: {valid}")
    return resolved


def use_case_info(name: str | None) -> dict[str, Any]:
    return copy.deepcopy(_use_cases_raw()["presets"][resolve_use_case(name)])


def list_presets() -> dict[str, Any]:
    return {
        "use_cases": use_cases(),
        "materials": materials(),
        "materials_disclaimer": materials_meta()["disclaimer"],
    }
