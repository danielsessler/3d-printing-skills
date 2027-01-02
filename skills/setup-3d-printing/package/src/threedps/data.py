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


# What the user can pick instead of the use-case preset: walls and infill %.
STRENGTHS: dict[str, tuple[int, float]] = {"light": (2, 10.0), "normal": (3, 15.0), "strong": (4, 30.0)}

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


def uv_severity(material: dict[str, Any]) -> str | None:
    """Finding severity for sustained outdoor use, or None when UV resistance is adequate."""
    return {"low": "error", "low_medium": "error", "medium_low": "warning"}.get(str(material.get("uv_resistance")))


def service_temp_c(brief: dict[str, Any]) -> float | None:
    """Declared service temperature, or the minimum assumed for hot/dishwasher use."""
    if brief.get("max_service_temp_c") is not None:
        return float(brief["max_service_temp_c"])
    return 65.0 if brief.get("environment") in {"hot", "dishwasher"} else None


def material_suits(key: str, brief: dict[str, Any]) -> bool:
    """Preferred for the use case and not ruled out by the brief's UV or heat exposure."""
    preset = use_case_info(brief["use_case"])
    if key not in (preset.get("material_preferences") or ["pla"]):
        return False
    material = material_info(key) or {}
    outdoor = brief.get("environment") == "outdoor" or preset.get("requires_uv_resistance")
    if outdoor and uv_severity(material) == "error":
        return False
    temp = service_temp_c(brief)
    return temp is None or temp <= float(material.get("heat_deflection_c", 55))


def recommend_material(brief: dict[str, Any]) -> str:
    """First preferred material that survives the brief's environment."""
    prefs = use_case_info(brief["use_case"]).get("material_preferences") or ["pla"]
    return next((key for key in prefs if material_suits(key, brief)), prefs[0])


def list_presets() -> dict[str, Any]:
    return {
        "use_cases": use_cases(),
        "materials": materials(),
        "materials_disclaimer": materials_meta()["disclaimer"],
    }
