"""Shared print brief schema, defaults and validation."""

from __future__ import annotations

import copy
import difflib
import json
import math
from pathlib import Path
from typing import Any

from .data import (
    STRENGTHS,
    material_suits,
    normalize_cutout_shape,
    normalize_material_key,
    recommend_material,
    resolve_use_case,
    use_case_info,
)

ENVIRONMENTS = ["indoor", "outdoor", "wet", "chemical", "dishwasher", "hot"]
LOADS = ["none", "light", "static", "dynamic", "impact"]
LOAD_DIRECTIONS = ["unknown", "xy", "z"]
SAFETY_CATEGORIES = ["none", "food", "child", "medical", "mains", "pressure", "overhead", "safety-critical"]
COSMETIC_LEVELS = ["low", "medium", "high"]
EFFICIENCY_PRIORITIES = ["strength_per_gram", "balanced", "material", "time"]
FIT_KINDS = ["press", "snug", "removable", "sliding", "rotating", "loose"]
SLICER_VALUES = {
    "auto",
    "bambu",
    "bambu-studio",
    "bambu_studio",
    "bambustudio",
    "orca",
    "orca-slicer",
    "orcaslicer",
    "orca_slicer",
    "prusa",
    "prusa-slicer",
    "prusaslicer",
    "prusa_slicer",
}

DEFAULT_BRIEF: dict[str, Any] = {
    "schema_version": 1,
    "name": None,
    "description": None,
    "use_case": "household",
    "environment": "indoor",
    "max_service_temp_c": None,
    "load": "none",
    "load_direction": "unknown",
    "safety_category": "none",
    "printer": None,
    "nozzle_mm": 0.4,
    "layer_height_mm": 0.2,
    "material": None,
    "material_cost_per_g": None,
    # None: nobody has decided yet. False is a refusal by the user.
    "supports_allowed": None,
    "cosmetic_priority": "medium",
    "clearances": [],
    "moving_parts": [],
    "bodies": None,
    "quantity": 1,
    "max_material_g": None,
    "max_time_min": None,
    "max_cost": None,
    "efficiency_priority": None,
    "strength": None,
    "minimize_material": False,
    "cutout_shape": "organic",
    "slicer": "auto",
    "bed_mm": None,
    "size_mm": None,
    "coupon_requested": False,
    "calibration_overrides": {},
    "assumptions": [],
}


CLEARANCE_FIELDS = {"name", "kind", "designed_mm", "measured_mm", "between", "axis", "notes"}
CALIBRATION_FIELDS = {"clearance_mm", "max_overhang_deg", "shrinkage_pct", "flow_multiplier"}


class BriefError(ValueError):
    """Raised when a brief contains invalid values."""


def _reject_unknown(raw: dict[str, Any], known: Any, where: str) -> None:
    """A misspelled field would silently drop a budget or safety gate, so it is an error."""
    for key in raw:
        if key in known or str(key).startswith("_"):
            continue
        close = difflib.get_close_matches(str(key), list(known), n=1)
        hint = f" Did you mean {close[0]!r}?" if close else " Put free-form notes in assumptions."
        raise BriefError(f"Unknown {where} field {key!r}.{hint}")


def _finite_number(value: Any, field: str, *, allow_none: bool = True, positive: bool = False) -> float | None:
    if value is None:
        if allow_none:
            return None
        raise BriefError(f"{field} is required")
    if isinstance(value, bool):
        raise BriefError(f"{field} must be a number, got {value!r}")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise BriefError(f"{field} must be a number, got {value!r}") from exc
    if not math.isfinite(number):
        raise BriefError(f"{field} must be finite, got {value!r}")
    if positive and number <= 0:
        raise BriefError(f"{field} must be positive, got {value!r}")
    return number


def _positive_number(value: Any, field: str, allow_none: bool = True) -> float | None:
    return _finite_number(value, field, allow_none=allow_none, positive=True)


def _positive_int(value: Any, field: str, *, allow_none: bool = False) -> int | None:
    if value is None:
        if allow_none:
            return None
        raise BriefError(f"{field} is required")
    if isinstance(value, bool):
        raise BriefError(f"{field} must be a positive integer")
    if isinstance(value, int):
        number = value
    elif isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise BriefError(f"{field} must be a positive integer")
        number = int(value)
    elif isinstance(value, str) and value.strip().lstrip("+").isdigit():
        number = int(value.strip())
    else:
        raise BriefError(f"{field} must be a positive integer")
    if number < 1:
        raise BriefError(f"{field} must be a positive integer")
    return number


def _parse_bool(value: Any, field: str, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in {0, 1}:
        return bool(value)
    if isinstance(value, str):
        low = value.strip().lower()
        if low in {"true", "yes", "1", "on"}:
            return True
        if low in {"false", "no", "0", "off"}:
            return False
    raise BriefError(f"{field} must be a boolean (true/false), got {value!r}")


def normalize_material(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise BriefError(f"material must be a string, got {value!r}")
    try:
        return normalize_material_key(value)
    except ValueError as exc:
        raise BriefError(str(exc)) from exc


def _validate_calibration(raw: Any, field: str) -> dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise BriefError(f"{field} must be an object")
    out: dict[str, Any] = {}
    if "clearance_mm" in raw:
        clear = raw["clearance_mm"]
        if not isinstance(clear, dict):
            raise BriefError(f"{field}.clearance_mm must be an object")
        clean_clear: dict[str, float] = {}
        for kind, value in clear.items():
            if not isinstance(kind, str) or not kind.strip():
                raise BriefError(f"{field}.clearance_mm keys must be fit names")
            number = _finite_number(value, f"{field}.clearance_mm.{kind}", allow_none=False)
            if number < 0:
                raise BriefError(f"{field}.clearance_mm.{kind} cannot be negative")
            clean_clear[kind.strip().lower()] = number
        out["clearance_mm"] = clean_clear
    if "max_overhang_deg" in raw and raw["max_overhang_deg"] is not None:
        limit = _finite_number(raw["max_overhang_deg"], f"{field}.max_overhang_deg", allow_none=False)
        if not (0 < limit <= 90):
            raise BriefError(f"{field}.max_overhang_deg must be in (0, 90]")
        out["max_overhang_deg"] = limit
    if "shrinkage_pct" in raw and raw["shrinkage_pct"] is not None:
        shrink = _finite_number(raw["shrinkage_pct"], f"{field}.shrinkage_pct", allow_none=False)
        if not (0 <= shrink <= 100):
            raise BriefError(f"{field}.shrinkage_pct must be in [0, 100]")
        out["shrinkage_pct"] = shrink
    if "flow_multiplier" in raw and raw["flow_multiplier"] is not None:
        flow = _finite_number(raw["flow_multiplier"], f"{field}.flow_multiplier", allow_none=False, positive=True)
        out["flow_multiplier"] = flow
    return out


def normalize_brief(raw: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return a complete, validated brief with defaults filled in."""
    data = copy.deepcopy(DEFAULT_BRIEF)
    if raw is not None:
        if not isinstance(raw, dict):
            raise BriefError("Brief must be a JSON object")
        _reject_unknown(raw, DEFAULT_BRIEF, "brief")
        for key, value in raw.items():
            if key in {"schema_version"} or str(key).startswith("_"):
                continue
            data[key] = value
        explicit_set: set[str] = set()
        config_fields = (
            "printer",
            "bed_mm",
            "nozzle_mm",
            "layer_height_mm",
            "material",
            "material_cost_per_g",
            "calibration_overrides",
        )
        if "_explicit_fields" in raw and isinstance(raw.get("_explicit_fields"), list):
            explicit_set.update(str(k) for k in raw["_explicit_fields"])
            # Hand edits after saving still count when they differ from defaults.
            for key in config_fields:
                if key in raw and raw[key] != DEFAULT_BRIEF[key]:
                    explicit_set.add(key)
        else:
            # A raw/hand-written brief: any config-driven key present is explicit.
            for key in config_fields:
                if key in raw:
                    explicit_set.add(key)
        explicit = sorted(explicit_set)
    else:
        explicit = []

    use_case = data.get("use_case")
    if use_case is not None and not isinstance(use_case, str):
        raise BriefError(f"use_case must be a string, got {use_case!r}")
    try:
        data["use_case"] = resolve_use_case(use_case)
    except ValueError as exc:
        raise BriefError(str(exc)) from exc
    preset = use_case_info(data["use_case"])

    env = str(data.get("environment") or "indoor").strip().lower()
    if env not in ENVIRONMENTS:
        raise BriefError(f"environment must be one of {ENVIRONMENTS}, got {env!r}")
    data["environment"] = env

    load = str(data.get("load") or "none").strip().lower()
    if load not in LOADS:
        raise BriefError(f"load must be one of {LOADS}, got {load!r}")
    data["load"] = load

    direction = str(data.get("load_direction") or "unknown").strip().lower()
    if direction not in LOAD_DIRECTIONS:
        raise BriefError(f"load_direction must be one of {LOAD_DIRECTIONS}, got {direction!r}")
    data["load_direction"] = direction

    safety = str(data.get("safety_category") or "none").strip().lower()
    if safety not in SAFETY_CATEGORIES:
        raise BriefError(f"safety_category must be one of {SAFETY_CATEGORIES}, got {safety!r}")
    data["safety_category"] = safety

    cosmetic = str(data.get("cosmetic_priority") or "medium").strip().lower()
    if cosmetic not in COSMETIC_LEVELS:
        raise BriefError(f"cosmetic_priority must be one of {COSMETIC_LEVELS}, got {cosmetic!r}")
    data["cosmetic_priority"] = cosmetic

    efficiency = data.get("efficiency_priority")
    if efficiency is None:
        efficiency = preset.get("efficiency_priority", "balanced")
    elif isinstance(efficiency, str):
        efficiency = efficiency.strip().lower()
    if efficiency not in EFFICIENCY_PRIORITIES:
        raise BriefError(f"efficiency_priority must be one of {EFFICIENCY_PRIORITIES}, got {efficiency!r}")
    data["efficiency_priority"] = efficiency

    strength = data.get("strength")
    if strength is not None:
        strength = str(strength).strip().lower()
        if strength not in STRENGTHS:
            raise BriefError(f"strength must be one of {list(STRENGTHS)} or null, got {strength!r}")
    data["strength"] = strength

    data["material"] = normalize_material(data.get("material"))
    data["material_cost_per_g"] = _positive_number(data.get("material_cost_per_g"), "material_cost_per_g")
    data["nozzle_mm"] = _positive_number(data.get("nozzle_mm"), "nozzle_mm", allow_none=False)
    data["layer_height_mm"] = _positive_number(data.get("layer_height_mm"), "layer_height_mm", allow_none=False)
    if data["layer_height_mm"] > data["nozzle_mm"]:
        raise BriefError("layer_height_mm cannot exceed nozzle_mm")
    service = _finite_number(data.get("max_service_temp_c"), "max_service_temp_c")
    if service is not None and service < -273.15:
        raise BriefError("max_service_temp_c cannot be below absolute zero")
    data["max_service_temp_c"] = service
    data["max_material_g"] = _positive_number(data.get("max_material_g"), "max_material_g")
    data["max_time_min"] = _positive_number(data.get("max_time_min"), "max_time_min")
    data["max_cost"] = _positive_number(data.get("max_cost"), "max_cost")

    data["quantity"] = _positive_int(data.get("quantity", 1), "quantity")
    data["bodies"] = _positive_int(data.get("bodies"), "bodies", allow_none=True)

    if data["supports_allowed"] is not None:
        data["supports_allowed"] = _parse_bool(data["supports_allowed"], "supports_allowed")
    data["coupon_requested"] = _parse_bool(data.get("coupon_requested", False), "coupon_requested")
    data["minimize_material"] = _parse_bool(data.get("minimize_material", False), "minimize_material")
    try:
        data["cutout_shape"] = normalize_cutout_shape(data.get("cutout_shape"))
    except ValueError as exc:
        raise BriefError(str(exc)) from exc

    for field in ("bed_mm", "size_mm"):
        value = data.get(field)
        if value is None:
            continue
        if not isinstance(value, (list, tuple)) or len(value) != 3:
            raise BriefError(f"{field} must be [x, y, z] in millimetres")
        data[field] = [_positive_number(v, field, allow_none=False) for v in value]

    clearances = data.get("clearances", [])
    if not isinstance(clearances, list):
        raise BriefError("clearances must be a list")
    clean_clearances: list[dict[str, Any]] = []
    for idx, entry in enumerate(clearances):
        if not isinstance(entry, dict):
            raise BriefError(f"clearances[{idx}] must be an object")
        if "name" in entry and entry["name"] is not None and not isinstance(entry["name"], str):
            raise BriefError(f"clearances[{idx}].name must be a string")
        if "kind" in entry and entry["kind"] is not None and not isinstance(entry["kind"], str):
            raise BriefError(f"clearances[{idx}].kind must be a string")
        _reject_unknown(entry, CLEARANCE_FIELDS, f"clearances[{idx}]")
        clean = dict(entry)
        for field in ("designed_mm", "measured_mm"):
            if clean.get(field) is None:
                continue
            value = _finite_number(clean[field], f"clearances[{idx}].{field}", allow_none=False)
            if value < 0 and str(clean.get("kind") or "").lower() != "press":
                raise BriefError(f"clearances[{idx}].{field} can only be negative (an overlap) for a press fit")
            clean[field] = value
        between = clean.get("between")
        if between is not None:
            if not isinstance(between, list) or len(between) != 2 or any(not isinstance(n, str) or not n.strip() for n in between) or between[0] == between[1]:
                raise BriefError(f"clearances[{idx}].between must name the two parts of the joint, such as [\"lid\", \"box\"]")
            if clean.get("axis") is None:
                raise BriefError(f"clearances[{idx}] needs axis, the direction in which the two parts go together (x, y, z or [dx, dy, dz])")
            from .fits import parse_axis

            try:
                parse_axis(clean["axis"])
            except ValueError as exc:
                raise BriefError(f"clearances[{idx}].{exc}") from exc
        clean_clearances.append(clean)
    data["clearances"] = clean_clearances

    if not isinstance(data.get("moving_parts", []), list):
        raise BriefError("moving_parts must be a list")
    assumptions = data.get("assumptions", [])
    if not isinstance(assumptions, list) or any(not isinstance(a, str) for a in assumptions):
        raise BriefError("assumptions must be a list of strings")
    if isinstance(data.get("calibration_overrides"), dict):
        _reject_unknown(data["calibration_overrides"], CALIBRATION_FIELDS, "calibration_overrides")
    data["calibration_overrides"] = _validate_calibration(data.get("calibration_overrides", {}), "calibration_overrides")

    slicer = data.get("slicer")
    if slicer is None or (isinstance(slicer, str) and not slicer.strip()):
        slicer = "auto"
    if not isinstance(slicer, str):
        raise BriefError(f"slicer must be a string, got {slicer!r}")
    slicer_key = slicer.strip().lower()
    if slicer_key not in SLICER_VALUES:
        raise BriefError(
            f"Unknown slicer {slicer!r}. Use auto, bambu-studio, orcaslicer or prusaslicer."
        )
    data["slicer"] = slicer_key

    for field in ("name", "description", "printer"):
        value = data.get(field)
        if value is not None and not isinstance(value, str):
            raise BriefError(f"{field} must be a string or null")
        if isinstance(value, str) and not value.strip():
            value = None
        data[field] = value

    data["_explicit_fields"] = explicit
    return data


def load_brief(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise BriefError(f"Brief file not found: {p}")
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise BriefError(f"Invalid JSON in brief {p}: {exc}") from exc
    if not isinstance(raw, dict):
        raise BriefError("Brief must be a JSON object")
    return normalize_brief(raw)


def _strip_private(brief: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in brief.items() if not str(k).startswith("_")}


def save_brief(brief: dict[str, Any], path: str | Path) -> Path:
    p = Path(path)
    normalized_full = normalize_brief(brief)
    normalized = _strip_private(normalized_full)
    normalized["_explicit_fields"] = normalized_full.get("_explicit_fields", [])
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(normalized, indent=2) + "\n")
    return p


def brief_template(name: str | None = None, **overrides: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {"name": name, **overrides}
    brief = normalize_brief(raw)
    brief["assumptions"] = [
        "Defaults filled automatically; edit before printing if any assumption is wrong."
    ]
    return brief


def _valid_bed(value: Any) -> list[float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        return None
    out: list[float] = []
    for item in value:
        try:
            number = _finite_number(item, "bed_mm", allow_none=False, positive=True)
        except BriefError:
            return None
        out.append(float(number))
    return out


def calibration_key(material: str, nozzle_mm: float) -> str:
    return f"{material}@{float(nozzle_mm):g}"


def calibration_for(calibration: Any, material: str, nozzle_mm: float) -> dict[str, Any]:
    """Calibration that applies to one material and nozzle.

    Shared top-level values apply to every material, unless the measurement that
    produced them was tagged with a different one (files from before 0.3.0).
    """
    cal = calibration if isinstance(calibration, dict) else {}
    measurements = [m for m in cal.get("measurements") or [] if isinstance(m, dict)]

    def tagged_material(record: dict[str, Any]) -> str | None:
        try:
            return normalize_material_key(record.get("material"))
        except ValueError:
            return None

    def from_other_material(field: str, value: Any, kind: str | None = None) -> bool:
        source = next(
            (
                m
                for m in reversed(measurements)
                if not m.get("profile") and m.get(field) == value and (kind is None or m.get("clearance_kind") == kind)
            ),
            None,
        )
        tag = tagged_material(source) if source else None
        return tag is not None and tag != material

    out = _validate_calibration({k: v for k, v in cal.items() if k in CALIBRATION_FIELDS}, "config.calibration")
    for field in ("max_overhang_deg", "shrinkage_pct", "flow_multiplier"):
        if field in out and from_other_material(field, out[field]):
            del out[field]
    out["clearance_mm"] = {
        kind: value
        for kind, value in (out.get("clearance_mm") or {}).items()
        if not from_other_material("measured_mm", value, kind)
    }
    key = calibration_key(material, nozzle_mm)
    profiles = cal.get("profiles") if isinstance(cal.get("profiles"), dict) else {}
    profile = _validate_calibration(profiles.get(key), f"config.calibration.profiles.{key}")
    out["clearance_mm"].update(profile.pop("clearance_mm", {}))
    out.update(profile)
    return out


def apply_config_defaults(brief: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    """Fill unset fields from the user's workshop config without mutating inputs."""
    merged = copy.deepcopy(brief)
    explicit = set(merged.get("_explicit_fields", []))
    cfg = config if isinstance(config, dict) else {}
    printer = cfg.get("printer") if isinstance(cfg.get("printer"), dict) else {}
    defaults = cfg.get("defaults") if isinstance(cfg.get("defaults"), dict) else {}

    if "printer" not in explicit and not merged.get("printer"):
        name = printer.get("name")
        if isinstance(name, str) and name.strip():
            merged["printer"] = name.strip()
    if "bed_mm" not in explicit and merged.get("bed_mm") is None:
        bed = _valid_bed(printer.get("bed_mm"))
        if bed:
            merged["bed_mm"] = bed
    if "nozzle_mm" not in explicit:
        try:
            nozzle = _finite_number(printer.get("nozzle_mm"), "config.printer.nozzle_mm", positive=True)
        except BriefError:
            nozzle = None
        if nozzle:
            merged["nozzle_mm"] = nozzle
    if "layer_height_mm" not in explicit:
        try:
            layer = _finite_number(defaults.get("layer_height_mm"), "config.defaults.layer_height_mm", positive=True)
        except BriefError:
            layer = None
        if layer:
            merged["layer_height_mm"] = layer
    if "material" not in explicit and not merged.get("material"):
        cfg_mat = defaults.get("material")
        if cfg_mat:
            try:
                loaded = normalize_material(cfg_mat)
            except BriefError:
                loaded = None
            if loaded and material_suits(loaded, merged):
                merged["material"] = loaded
            elif loaded:
                merged["_unsuitable_default_material"] = loaded
    if "material_cost_per_g" not in explicit and merged.get("material_cost_per_g") is None:
        try:
            price = _finite_number(defaults.get("price_per_g"), "config.defaults.price_per_g", positive=True)
        except BriefError:
            price = None
        if price:
            merged["material_cost_per_g"] = price

    if float(merged.get("layer_height_mm", 0.2)) > float(merged.get("nozzle_mm", 0.4)):
        raise BriefError("layer_height_mm cannot exceed nozzle_mm after applying workshop defaults")

    calibration = calibration_for(
        cfg.get("calibration"), merged.get("material") or recommend_material(merged), merged["nozzle_mm"]
    )
    user_overrides = merged.get("calibration_overrides") or {}
    if isinstance(user_overrides, dict):
        for key, value in user_overrides.items():
            if key == "clearance_mm" and isinstance(value, dict):
                merged_clear = dict(calibration.get("clearance_mm") or {})
                merged_clear.update(value)
                calibration["clearance_mm"] = merged_clear
            elif value is not None:
                calibration[key] = value
    merged["calibration_overrides"] = calibration
    return merged
