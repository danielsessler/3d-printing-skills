"""Use-case, material, safety, budget and verdict rules.

Turns measured mesh facts + brief + config (+ optional slice result) into
graded findings, a verdict tier and a material-saving report.
"""

from __future__ import annotations

from typing import Any

from .brief import calibration_for, normalize_material
from .data import STRENGTHS, material_info, materials, recommend_material, service_temp_c, use_case_info, uv_severity
from .hardware import fit_adjustment_mm

TIER_FAIL = "FAIL"
TIER_SUPPORTS = "NEEDS SUPPORTS"
TIER_CAUTION = "CAUTION — TEST FIRST"
TIER_PASS = "PASS (static)"
TIER_READY = "READY (sliced)"
DEFAULT_MAX_BRIDGE_MM = 20.0


def _merge_calibration(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    out = dict(base or {})
    for key, value in (extra or {}).items():
        if key == "clearance_mm" and isinstance(value, dict):
            merged = dict(out.get("clearance_mm") or {})
            merged.update(value)
            out["clearance_mm"] = merged
        elif value is not None:
            out[key] = value
    return out

FIT_TOLERANCES_MM = {
    # per-side clearance ranges for desktop FDM, heuristic defaults
    # A press fit may overlap a little, such as a toothed shaft that bites into its hole.
    "press": (-0.10, 0.05),
    "snug": (0.05, 0.15),
    "removable": (0.15, 0.30),
    "sliding": (0.20, 0.40),
    "rotating": (0.25, 0.50),
    # Things dropped in with play on purpose, such as a bottle in a cup.
    "loose": (0.40, 10.0),
}

SAFETY_TEXT = {
    "food": "Food contact: FDM layer lines are porous and most filaments/additives are not food-certified. Do not certify as food-safe; use a certified material/coating or another process.",
    "child": "Child use: 3D prints are not certified toy-safe (e.g. EN 71 / ASTM F963). Check for small detachable parts and sharp points; do not approve as child-safe.",
    "medical": "Medical use: not biocompatible or sterilisation-certified. Do not rely on this print for medical use.",
    "mains": "Mains electricity: printed parts are not certified electrical insulation/enclosures. Do not use for mains-powered assemblies without certified components.",
    "pressure": "Pressure: FDM parts are not certified pressure vessels and can fail unpredictably.",
    "overhead": "Overhead/public load: layer adhesion and fatigue are unverified; a failure could injure someone.",
    "safety-critical": "Safety-critical use: geometry checks cannot certify strength or safety. Independent engineering and physical testing are required.",
}


def _finding(
    findings: list[dict[str, Any]],
    *,
    fid: str,
    severity: str,
    category: str,
    message: str,
    fix: str | None = None,
    location: Any = None,
    source: str = "3dps",
) -> None:
    findings.append(
        {
            "id": fid,
            "severity": severity,  # error | decision | warning | info | gate
            "category": category,
            "message": message,
            "fix": fix,
            "location": location,
            "source": source,
        }
    )


def wall_count(brief: dict[str, Any], preset: dict[str, Any]) -> int:
    """Perimeters to print with: recommended, or the floor when material/time comes first."""
    minimum = int(preset.get("min_perimeters", 1))
    if brief.get("efficiency_priority") in {"material", "time"}:
        return minimum
    return max(int(preset.get("recommended_perimeters", minimum)), minimum)


def print_settings(brief: dict[str, Any], preset: dict[str, Any]) -> tuple[int, float]:
    """Walls and infill to print with: the user's chosen strength, or the use-case preset."""
    if brief.get("strength"):
        return STRENGTHS[brief["strength"]]
    return wall_count(brief, preset), float(preset.get("infill_pct", 15))


def _effective_material(brief: dict[str, Any]) -> tuple[str, bool]:
    """Return (material key, chosen_automatically)."""
    if brief.get("material"):
        return brief["material"], False
    return recommend_material(brief), True


def _fit_findings(brief: dict[str, Any], config_cal: dict[str, Any], findings: list[dict[str, Any]], material_key: str | None = None) -> bool:
    """Validate declared clearances; return True if a test coupon is advised."""
    coupon = False
    extra = fit_adjustment_mm(material_key)
    clearances = brief.get("clearances") or []
    cal_clear = (config_cal or {}).get("clearance_mm") or {}
    for idx, entry in enumerate(clearances):
        if not isinstance(entry, dict):
            _finding(
                findings,
                fid=f"FIT-{idx}",
                severity="warning",
                category="fits",
                message="Clearance entry is not an object; expected {name, kind, measured_mm}.",
            )
            continue
        name = entry.get("name") or f"fit {idx + 1}"
        kind = str(entry.get("kind") or "").lower()
        # A gap measured in the model beats the declared one; verify adds it from the assembled parts.
        modelled = entry.get("model_mm")
        designed = entry.get("designed_mm") if modelled is None else modelled
        measured = entry.get("measured_mm")
        # Older briefs only have measured_mm and used it for the modelled gap too.
        confirmed = designed is not None and measured is not None
        value = measured if measured is not None else designed
        label = "measured" if measured is not None else "designed" if modelled is None else "modelled"
        if kind not in FIT_TOLERANCES_MM:
            _finding(
                findings,
                fid=f"FIT-{idx}",
                severity="info",
                category="fits",
                message=f"{name}: clearance recorded without a recognised fit check (kind={kind!r}, {label}={value!r}).",
            )
            continue
        if value is None:
            _finding(
                findings,
                fid=f"FIT-{idx}",
                severity="warning",
                category="fits",
                message=f"{name}: {kind} fit declared but no clearance was provided.",
                fix="Add the modelled per-side gap as designed_mm; print a test coupon when unsure.",
            )
            coupon = True
            continue
        low, high = FIT_TOLERANCES_MM[kind]
        if kind not in {"press", "loose"}:
            # Some plastics ooze or swell more than PLA, so they may have a wider gap.
            high += extra
        # Coupon calibration maps modelled gaps to fits, so it does not apply to a caliper reading.
        calibrated = isinstance(cal_clear.get(kind), (int, float)) and not confirmed
        if calibrated:
            target = float(cal_clear[kind])
            low, high = max(-0.10 if kind == "press" else 0.0, target - 0.05), target + 0.05
        if value < low - 1e-9:
            _finding(
                findings,
                fid=f"FIT-{idx}",
                severity="error",
                category="fits",
                message=f"{name}: {label} per-side clearance {value:.2f} mm is below the {kind} range ({low:.2f}–{high:.2f} mm).",
                fix=f"Increase the gap to about {low:.2f}–{high:.2f} mm per side, or print a test coupon.",
            )
            coupon = True
        elif value > high + 1e-9:
            _finding(
                findings,
                fid=f"FIT-{idx}",
                severity="warning",
                category="fits",
                message=f"{name}: {label} per-side clearance {value:.2f} mm is looser than the {kind} range ({low:.2f}–{high:.2f} mm).",
                fix=f"Tighten to about {low:.2f}–{high:.2f} mm per side if the fit matters, or declare it as loose if the play is intended.",
            )
        elif not calibrated and not confirmed and kind != "loose":
            _finding(
                findings,
                fid=f"FIT-{idx}-CAL",
                severity="warning",
                category="fits",
                message=f"{name}: {label} per-side clearance {value:.2f} mm is inside the heuristic {kind} range ({low:.2f}–{high:.2f} mm), but this printer/material is not calibrated."
                + (f" {str(material_key).upper()} usually needs about {extra:g} mm more per side than PLA." if extra and value < low + extra - 1e-9 else ""),
                fix="Print a test coupon and record the socket that fits with `3dps calibrate record --clearance-kind "
                + kind
                + " --clearance-mm <value> --material <material>`.",
            )
            coupon = True
    return coupon


def estimate_material(
    metrics: dict[str, Any],
    material_key: str,
    *,
    nozzle_mm: float,
    perimeters: int,
    infill_pct: float,
    quantity: int = 1,
    coupon_requested: bool = False,
    coupon_g: float = 0.0,
    coupon_time_min: float = 0.0,
    layer_height_mm: float = 0.2,
) -> dict[str, Any]:
    """Heuristic filament/time estimate from mesh volume, surface area and supports."""
    mat = material_info(material_key) or {"density_g_cm3": 1.24, "name": material_key}
    density = float(mat.get("density_g_cm3", 1.24))
    volume = float(metrics.get("volume_mm3") or 0.0)
    area = float(metrics.get("surface_area_mm2") or 0.0)
    line_width = max(nozzle_mm * 1.05, 0.25)
    # Fitted to 66 Bambu Studio slices of 22 parts; off by 5% (rms) on parts left out of the fit.
    # Upright faces get walls, flat ones top and bottom layers, and thin parts are solid before either is full.
    flat = float(metrics.get("flat_area_mm2", area / 3))
    wanted = max(area - flat, 0.0) * perimeters * line_width + flat * 0.82
    share = wanted / volume if volume > 0 else 0.0
    shell_vol = volume * share / (1.0 + share**6) ** (1 / 6)
    interior = max(0.0, volume - shell_vol)
    infill_vol = interior * (infill_pct / 100.0)
    part_vol = shell_vol + infill_vol
    support_vol = float((metrics.get("overhang") or {}).get("estimated_support_volume_mm3") or 0.0)
    purge_g = 0.0
    part_g = part_vol * density / 1000.0
    support_g = support_vol * density / 1000.0
    total_one = part_g + support_g + purge_g
    total_g = total_one * quantity + (float(coupon_g) if coupon_requested else 0.0)
    # Fitted to 68 Bambu Studio slices of 17 parts for a fast enclosed printer.
    height = float((metrics.get("extents_mm") or [0, 0, 0])[2])
    layers = max(1.0, height / layer_height_mm)
    # Finer nozzles and layers push less plastic; the hotend limits the coarse end.
    flow_mm3_s = min(12.5 * (nozzle_mm / 0.4) * (layer_height_mm / 0.2), 18.0)
    per_layer_s = max(float(mat.get("min_layer_time_s", 5)), 1.6 + (part_vol + support_vol) / layers / flow_mm3_s)
    time_one_min = 1.5 + layers * per_layer_s / 60.0
    total_time_min = time_one_min * quantity + (float(coupon_time_min) if coupon_requested else 0.0)
    return {
        "method": "heuristic",
        "note": "Heuristic estimate from mesh volume/surface area and use-case settings. Weight is typically within ±15%; time assumes a fast printer, can be off by half, and is longer on slower printers or with nozzles below 0.4 mm. Slice for measured values.",
        "material": material_key,
        "density_g_cm3": density,
        "settings_used": {
            "perimeters": perimeters,
            "infill_pct": infill_pct,
            "line_width_mm": round(line_width, 3),
            "quantity": quantity,
            "coupon_requested": coupon_requested,
        },
        "part_g": round(part_g, 2),
        "support_g": round(support_g, 2),
        "purge_g": round(purge_g, 2),
        "coupon_g": round(float(coupon_g) if coupon_requested else 0.0, 2),
        "per_unit_g": round(total_one, 2),
        "total_g": round(total_g, 2),
        "per_unit_time_min": round(time_one_min, 1),
        "time_min": round(total_time_min, 1),
        "volumes_mm3": {
            "part": round(part_vol, 1),
            "support": round(support_vol, 1),
            "solid": round(volume, 1),
        },
    }


def _savings_tips(
    metrics: dict[str, Any],
    preset: dict[str, Any],
    brief: dict[str, Any],
    estimate: dict[str, Any],
    wall_saving: dict[str, Any] | None = None,
) -> list[str]:
    tips: list[str] = []
    density = estimate["density_g_cm3"]
    overhang = metrics.get("overhang") or {}
    support_g = estimate["support_g"]
    if support_g >= 0.2:
        tips.append(
            f"Supports are estimated at {support_g:.1f} g: try another orientation, chamfers/teardrops, or splitting the part before enabling supports."
        )
    current_over = overhang.get("area_mm2", 0.0)
    current_fit = metrics.get("fits_bed_current")
    if current_over > 5:
        for cand in metrics.get("orientation_candidates", []):
            if cand.get("fits_bed") and cand.get("overhang_area_mm2", current_over) < current_over * 0.5:
                e = cand["euler_xyz_deg"]
                saved_support_g = max(0.0, support_g - 0.0)
                tips.append(
                    f"Orientation candidate (rotation xyz {e}°) cuts overhang area from {current_over:.0f} to {cand['overhang_area_mm2']:.0f} mm² and could save up to ~{saved_support_g:.1f} g of support plus print time."
                )
                break
    prefs = preset.get("material_preferences") or []
    if wall_saving:
        tips.append(
            f"Walls use {wall_saving['from_perimeters']} perimeters (minimum for this use case is {wall_saving['to_perimeters']}); reducing to the minimum would save ~{wall_saving['saves_g']:.1f} g per copy but reduce durability."
        )
    # Never suggest lowering infill below the use-case floor: infill_pct in the
    # preset is already the strength floor; only higher values could be reduced.
    if brief.get("material") and prefs and brief["material"] not in prefs:
        tips.append(
            f"Material {brief['material']} is not the preferred choice for {brief.get('use_case')}; switching to {prefs[0]} fits the use case better."
        )
    if brief.get("minimize_material"):
        shape = brief.get("cutout_shape", "organic")
        tips.insert(
            0,
            f"Material minimization requested (cut-out shape: {shape}): wide, thin plates can save plastic with symmetrical "
            f"cut-outs with `3dps lighten <part.stl> -o <light.stl> --brief <brief.json> --shape {shape}` "
            "(`--style skeleton` opens more, heuristic only, not FEA). Thick parts are mostly sparse infill, so new "
            "hole walls often cost more than they save: the tool keeps the solid part when there is no clear net saving. "
            "Verify both versions and keep the lightened one only if material/time drops without lowering the verdict.",
        )
    if not tips:
        tips.append("No obvious material savings: geometry and supports are already near the use-case minimums.")
    return tips


def evaluate(
    brief: dict[str, Any],
    metrics: dict[str, Any],
    config: dict[str, Any] | None = None,
    lint_result: dict[str, Any] | None = None,
    slice_result: dict[str, Any] | None = None,
    extra_findings: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Evaluate facts against the brief. Returns report dict (without file metadata)."""
    config = config or {}
    if slice_result is not None and slice_result.get("available") is False:
        slice_result = None
    preset = use_case_info(brief["use_case"])
    material_key, auto_material = _effective_material(brief)
    try:
        material_key = normalize_material(material_key) or "pla"
    except Exception:
        material_key = "pla" if not material_info(material_key) else material_key
    material = material_info(material_key) or materials()["pla"]
    calibration = _merge_calibration(
        calibration_for(config.get("calibration"), material_key, float(brief.get("nozzle_mm") or 0.4)),
        brief.get("calibration_overrides") or {},
    )

    findings: list[dict[str, Any]] = []
    safety_gate = bool(preset.get("safety_gate"))
    safety_cat = brief.get("safety_category", "none")
    coupon_recommended = False

    # 1. Material / environment / safety
    if auto_material:
        _finding(
            findings,
            fid="MAT-000",
            severity="info",
            category="material",
            message=f"No material specified; recommended {material['name']} ({material_key}) for {brief['use_case']}.",
            fix="Set brief.material once you know which filament you will load.",
        )
    unsuitable = brief.get("_unsuitable_default_material")
    if auto_material and unsuitable:
        _finding(
            findings,
            fid="MAT-008",
            severity="warning",
            category="material",
            message=f"The workshop default {materials()[unsuitable]['name']} does not suit this {brief['use_case']} part; checked with {material['name']} instead.",
            fix=f"Load {material_key} and set brief.material={material_key}, or set brief.material={unsuitable} to check the default anyway.",
        )
    prefs = preset.get("material_preferences") or []
    if prefs and material_key not in prefs:
        _finding(
            findings,
            fid="MAT-001",
            severity="warning",
            category="material",
            message=f"{material['name']} is not preferred for '{brief['use_case']}' (preferred: {', '.join(materials().get(p, {}).get('name', p) for p in prefs)}).",
            fix=f"Use {prefs[0]} or justify keeping {material_key}.",
        )
    footprint = max((metrics.get("extents_mm") or [0, 0])[:2])
    printer_cfg = config.get("printer") if isinstance(config.get("printer"), dict) else {}
    enclosure = material.get("enclosure")
    if printer_cfg.get("enclosed") is not True and (enclosure == "required" or (enclosure == "recommended" and footprint > 100)):
        known = "the printer has none" if printer_cfg.get("enclosed") is False else "it is not known whether the printer has one"
        _finding(
            findings,
            fid="MAT-009",
            severity="warning",
            category="material",
            message=f"{material['name']} needs an enclosure to print this without warping or cracking, and {known}.",
            fix="Record it with `3dps setup preferences --enclosure yes|no`; without one, use PETG, a smaller part or a brim.",
        )
    env = brief.get("environment", "indoor")
    if env == "outdoor" or preset.get("requires_uv_resistance"):
        uv = uv_severity(material)
        if uv:
            _finding(
                findings,
                fid="MAT-002",
                severity=uv,
                category="material",
                message=f"{material['name']} has {str(material.get('uv_resistance')).replace('_', '-')} UV resistance and is a poor fit for sustained outdoor use.",
                fix="Choose ASA (best UV/heat), or PETG for milder outdoor use; avoid PLA in sun/heat.",
            )
    service_t = service_temp_c(brief)
    assumed_service = brief.get("max_service_temp_c") is None
    if service_t is not None:
        hd = float(material.get("heat_deflection_c", 55))
        source = "assumed minimum service temperature" if assumed_service else "service temperature"
        note = " (hot/dishwasher environment; set max_service_temp_c for a precise check)" if assumed_service else ""
        if service_t > hd:
            _finding(
                findings,
                fid="MAT-003",
                severity="error",
                category="material",
                message=f"{source.capitalize()} {service_t:g} °C exceeds {material['name']} typical heat deflection (~{hd:g} °C).{note}",
                fix="Choose a higher-temperature material (e.g. ASA/ABS for ~85-100 °C, PA/PC above that) and verify with the datasheet.",
            )
        elif service_t > hd - 10:
            _finding(
                findings,
                fid="MAT-004",
                severity="warning",
                category="material",
                message=f"{source.capitalize()} {service_t:g} °C is close to {material['name']} heat deflection (~{hd:g} °C); little safety margin.{note}",
                fix="Add a hotter-material option or test at temperature.",
            )
            coupon_recommended = True
    if env == "wet" and material_key == "pla":
        _finding(
            findings,
            fid="MAT-006",
            severity="warning",
            category="material",
            message="PLA is a weaker choice for prolonged wet/marine use (moisture uptake, gradual degradation).",
            fix="Prefer PETG, ASA or PA for wet environments; seal/coat if keeping PLA.",
        )
    if env == "chemical" and material_key in {"pla", "abs"}:
        _finding(
            findings,
            fid="MAT-007",
            severity="warning",
            category="material",
            message=f"{material['name']} has limited chemical resistance; solvent/chemical exposure can craze or dissolve it.",
            fix="Verify the chemical compatibility chart for the specific agent; PETG/PA/PC are often better but depend on the chemical.",
        )
    if preset.get("impact_tolerance") == "high" and material.get("impact") == "low":
        _finding(
            findings,
            fid="MAT-005",
            severity="warning",
            category="material",
            message=f"{material['name']} is brittle for a rough/high-impact use case.",
            fix="Prefer PETG or ASA class material; if keeping PLA, thicken walls and add generous fillets.",
        )
    if brief.get("load") in {"static", "dynamic", "impact"}:
        if brief.get("load_direction") == "z":
            _finding(
                findings,
                fid="LOAD-001",
                severity="warning",
                category="strength",
                message="Load is declared along Z (across layer lines), the weakest direction for FDM parts.",
                fix="Reorient the part so tensile/impact loads run in the XY plane, or add ribs/material along the load path. Physical load test required.",
            )
            coupon_recommended = True
        elif brief.get("load_direction") == "unknown":
            _finding(
                findings,
                fid="LOAD-002",
                severity="warning",
                category="strength",
                message="Load declared but load direction is unknown; orientation could not be checked against layer lines.",
                fix="Declare load_direction (xy or z); prefer xy. Physical load test required for structural parts.",
            )
            coupon_recommended = True
    elif brief["use_case"] == "mechanical-load" and brief.get("load") == "none":
        _finding(
            findings,
            fid="LOAD-003",
            severity="warning",
            category="strength",
            message="The use case is mechanical-load but no load is declared, so strength across layer lines was not considered.",
            fix="Set brief.load (light, static, dynamic or impact) and brief.load_direction, or choose a use case without load.",
        )
    if safety_gate or safety_cat != "none":
        cats = [safety_cat] if safety_cat != "none" else []
        if preset.get("safety_gate"):
            cats.append("food" if brief["use_case"] == "food-contact" else "child" if brief["use_case"] == "child-toy" else "safety-critical")
        for cat in dict.fromkeys(cats):
            _finding(
                findings,
                fid="SAFE-001",
                severity="gate",
                category="safety",
                message=SAFETY_TEXT.get(cat, SAFETY_TEXT["safety-critical"]),
                fix="Do not treat this report as certification. Get appropriate certification/testing or choose a different process.",
            )
        safety_gate = True

    # 2. Mesh / geometry blockers
    if (
        not metrics.get("watertight")
        or not metrics.get("winding_consistent")
        or metrics.get("is_volume") is False
    ):
        _finding(
            findings,
            fid="MESH-001",
            severity="error",
            category="mesh",
            message=(
                "Mesh is not a clean closed solid "
                f"(watertight={metrics.get('watertight')}, winding_consistent={metrics.get('winding_consistent')}, "
                f"is_volume={metrics.get('is_volume')})."
            ),
            fix="Repair the mesh or fix the CAD source so it is watertight with consistent outward normals.",
        )
    if not metrics.get("units_plausible"):
        _finding(
            findings,
            fid="MESH-002",
            severity="warning",
            category="mesh",
            message=f"Implausible size {metrics.get('extents_mm')} mm; STL has no units (exported in inches/cm/m?).",
            fix="Scale to millimetres in CAD or slicer and re-export.",
        )
    size = metrics.get("extents_mm") or [0.0, 0.0, 0.0]
    expected = brief.get("size_mm")
    if expected:
        pairs = list(zip(sorted(size), sorted(expected)))
        if any(abs(have - want) > max(0.5, want * 0.01) for have, want in pairs):
            ratio = sorted(want / have for have, want in pairs if have > 0)
            unit = next(
                (name for name, factor in (("inches", 25.4), ("centimetres", 10.0), ("metres", 1000.0)) if len(ratio) == 3 and abs(ratio[0] / factor - 1) < 0.02 and abs(ratio[2] / factor - 1) < 0.02),
                None,
            )
            _finding(
                findings,
                fid="SIZE-001",
                severity="error",
                category="mesh",
                message=f"The model measures {size} mm, but the brief expects {expected} mm." + (f" It looks exported in {unit}." if unit else ""),
                fix="Export the model in millimetres at the intended size, or correct brief.size_mm.",
            )
    elif metrics.get("unitless_format") and metrics.get("units_plausible") and max(size) < 10.0:
        _finding(
            findings,
            fid="SIZE-002",
            severity="warning",
            category="mesh",
            message=f"The model is only {max(size):g} mm at its largest. This file format has no units; if it was exported in inches, the part is {max(size) * 25.4:.0f} mm.",
            fix="Confirm the real size with the user and record it in brief.size_mm.",
        )
    if not metrics.get("fits_bed_current"):
        if metrics.get("fits_bed_if_xy_swapped"):
            _finding(
                findings,
                fid="BED-001",
                severity="warning",
                category="bed",
                message=f"Part {metrics.get('extents_mm')} does not fit the {metrics.get('bed_mm')} bed in current XY, but fits rotated 90° around Z.",
                fix="Rotate the part 90° about Z before slicing.",
            )
        else:
            _finding(
                findings,
                fid="BED-002",
                severity="error",
                category="bed",
                message=f"Part {metrics.get('extents_mm')} exceeds the {metrics.get('bed_mm')} build volume.",
                fix="Scale, split the part along a hidden plane, or use a larger printer.",
            )
    if metrics.get("clears_blocked_bed_area") is False:
        _finding(
            findings,
            fid="BED-006",
            severity="error",
            category="bed",
            message="Part fits the bed size but cannot avoid the area this printer keeps clear (for example for purging or cutting).",
            fix="Make the part a little smaller, cut the corner that overlaps, or split it.",
        )
    if not metrics.get("seated_at_z0"):
        _finding(
            findings,
            fid="BED-003",
            severity="warning",
            category="bed",
            message=f"Part is not seated at Z=0 (z_min={metrics.get('z_min_mm')} mm).",
            fix="Translate the part so its lowest point sits on Z=0 in print orientation.",
        )
    if metrics.get("floating_components", 0) > 0:
        _finding(
            findings,
            fid="MESH-003",
            severity="error",
            category="mesh",
            message=f"{metrics.get('floating_components')} body/component(s) do not touch the build plate (floating islands).",
            fix="Connect or support floating parts, or reorient; if print-in-place, every body still needs a path to the bed.",
        )
    declared_bodies = brief.get("bodies")
    if declared_bodies is None and metrics.get("body_count", 1) > 1:
        _finding(
            findings,
            fid="MESH-004",
            severity="warning",
            category="mesh",
            message=f"File contains {metrics.get('body_count')} separate bodies; one part was assumed.",
            fix="Set brief.bodies if this is intentional (e.g. print-in-place) and confirm gaps/clearances.",
        )
    elif declared_bodies is not None and metrics.get("body_count") != declared_bodies:
        _finding(
            findings,
            fid="MESH-005",
            severity="error",
            category="mesh",
            message=f"Brief declares {declared_bodies} bod(y/ies) but the mesh has {metrics.get('body_count')}.",
            fix="Fix the geometry or the brief; fused or extra bodies change the print.",
        )
    if metrics.get("bed_contact_area_mm2", 0) <= 0:
        _finding(
            findings,
            fid="BED-004",
            severity="error",
            category="bed",
            message="No face is in contact with the build plate.",
            fix="Orient a flat face onto the bed (Z=0) or add a base/raft-friendly surface.",
        )
    elif metrics.get("bed_contact_area_mm2", 0) < 20:
        _finding(
            findings,
            fid="BED-005",
            severity="warning",
            category="bed",
            message=f"Very small bed contact area ({metrics.get('bed_contact_area_mm2')} mm²); risk of detachment/warping.",
            fix="Add a brim or a wider base, or choose an orientation with more contact.",
        )

    # 3. Supports / overhangs / bridges
    overhang = metrics.get("overhang") or {}
    overhang_area = float(overhang.get("area_mm2") or 0.0)
    supports_allowed = bool(brief.get("supports_allowed"))
    orient_advice = None
    for cand in metrics.get("orientation_candidates", []):
        if cand.get("fits_bed") and cand.get("overhang_area_mm2", overhang_area) < overhang_area * 0.5:
            orient_advice = cand
            break
    if overhang_area > 1.0:
        est_support_g = estimate_material(
            metrics,
            material_key,
            nozzle_mm=float(brief.get("nozzle_mm", 0.4)),
            perimeters=1,
            infill_pct=0.0,
        )["support_g"]
        o_fix = "Reorient the part so overhangs stay <= the limit, or replace overhangs with chamfers/teardrops."
        if orient_advice:
            o_fix += f" Candidate orientation: rotate xyz {orient_advice['euler_xyz_deg']}° (overhang {orient_advice['overhang_area_mm2']:.0f} mm²)."
        count = int(overhang.get("patches") or 0)
        patches = f"; {count} places, the largest {overhang.get('largest_patch_mm2')} mm²" if count > 1 else ""
        if supports_allowed:
            _finding(
                findings,
                fid="SUP-001",
                severity="warning",
                category="supports",
                message=f"Supports needed: {overhang_area:.0f} mm² overhang beyond {overhang.get('limit_deg')}° (worst {overhang.get('worst_angle_deg')}°{patches}); est. support material ~{est_support_g:.1f} g. Supports are allowed by the brief.",
                fix=o_fix,
                location=overhang.get("spots", [])[:3],
            )
        else:
            undecided = brief.get("supports_allowed") is None
            _finding(
                findings,
                fid="SUP-002",
                severity="decision" if undecided else "error",
                category="supports",
                message=f"Supports required: {overhang_area:.0f} mm² overhang beyond {overhang.get('limit_deg')}° (worst {overhang.get('worst_angle_deg')}°{patches}), "
                + (
                    f"about {est_support_g:.1f} g of support material. The user has not decided about supports yet."
                    if undecided
                    else f"but the brief rules supports out (use-case policy: {preset.get('supports_policy')})."
                ),
                fix=o_fix + " Or let the user decide on supports and record it in brief.supports_allowed (true or false).",
                location=overhang.get("spots", [])[:3],
            )
        if supports_allowed and brief.get("cosmetic_priority") == "high":
            _finding(
                findings,
                fid="COS-001",
                severity="warning",
                category="supports",
                message="Appearance has high priority, but supports leave marks on the faces they touch.",
                fix="Turn the supported faces to a hidden side, split the part, or remove the overhang.",
                location=overhang.get("spots", [])[:3],
            )
    bridges = overhang.get("bridges") or []
    if bridges:
        max_bridge = float(overhang.get("max_bridge_mm") or DEFAULT_MAX_BRIDGE_MM)
        for br in bridges:
            span = float(br.get("span_mm") or 0.0)
            if span > max_bridge:
                _finding(
                    findings,
                    fid="SUP-003",
                    severity="warning",
                    category="supports",
                    message=f"Bridge span ~{span:g} mm ({br.get('area_mm2')} mm² at z={br.get('z_mm')} mm) exceeds the {max_bridge:g} mm unsupported guideline; long bridges sag.",
                    fix="Shorten the bridge, add a mid-support, or allow supports.",
                    location=[{"x": br.get("x"), "y": br.get("y"), "z": br.get("z_mm")}],
                )
                coupon_recommended = True
    elif float(overhang.get("bridge_area_mm2") or 0.0) > 25.0:
        _finding(
            findings,
            fid="SUP-003",
            severity="warning",
            category="supports",
            message=f"Large horizontal bridge/ceiling area ({overhang.get('bridge_area_mm2')} mm²); long bridges sag without support.",
            fix="Keep unsupported bridges short, add a mid-support feature, or allow supports.",
        )
        coupon_recommended = True

    # 4. Thin walls
    thin = metrics.get("thin_walls") or {}
    min_mm = thin.get("min_mm")
    floor = max(float(preset.get("min_wall_mm", 1.2)), float(brief.get("nozzle_mm", 0.4)))
    printable_min = float(brief.get("nozzle_mm", 0.4))
    if str(thin.get("method") or "").endswith("failed"):
        _finding(
            findings,
            fid="WALL-003",
            severity="warning",
            category="walls",
            message="Thin-wall measurement could not run; wall thickness is unverified.",
            fix="Check wall thickness in CAD (>= use-case floor) or inspect the slice; do not treat this as a pass.",
        )
        coupon_recommended = True
    if isinstance(min_mm, (int, float)):
        frac = float(thin.get("thin_area_fraction") or 0.0)
        # Engraved text or sharp ribs have many tiny faces: they count by area, not by number.
        if float(thin.get("thin_area_mm2") or 0.0) >= 10.0:
            frac = max(frac, float(thin.get("thin_fraction") or 0.0))
        if min_mm < printable_min and frac > 0.01:
            _finding(
                findings,
                fid="WALL-001",
                severity="error",
                category="walls",
                message=f"Walls thinner than one nozzle line: min {min_mm} mm vs nozzle {printable_min:g} mm ({frac * 100:.1f}% of sampled wall area/samples).",
                fix=f"Thicken thin regions to at least {floor:g} mm (use-case floor for {brief['use_case']}); see spots.",
                location=thin.get("spots", [])[:5],
            )
        elif min_mm < floor:
            speck = float(thin.get("thin_area_mm2") or 0.0) < 1.0 and frac < 0.0005
            sev = "error" if frac > 0.02 else "info" if speck else "warning"
            _finding(
                findings,
                fid="WALL-002",
                severity=sev,
                category="walls",
                message=f"Thin walls below the {brief['use_case']} floor of {floor:g} mm: min {min_mm} mm, p5 {thin.get('p5_mm')} mm ({frac * 100:.1f}% of sampled wall area/samples).",
                fix=f"Thicken to >= {floor:g} mm / {preset.get('recommended_perimeters')} perimeters; see spots.",
                location=thin.get("spots", [])[:5],
            )
        if frac <= 0.02 and min_mm < floor * 1.1:
            coupon_recommended = True

    if metrics.get("layers"):
        from .printability import LEVELS, judge_layers

        hard, reasons = judge_layers(metrics["layers"])
        if hard:
            _finding(
                findings,
                fid="PRINT-001",
                severity="warning",
                category="printing",
                message=f"{'Hard to print' if hard == len(LEVELS) - 1 else 'Needs care while printing'}: {'; '.join(reasons)}.",
                fix="Make free-standing parts at least 4 mm thick or a tenth of their height, join them more often, "
                "print openwork lying flat as separate panels, or use fewer and larger openings.",
            )
            coupon_recommended = True

    gap = metrics.get("smallest_gap_mm")
    if gap is not None and gap < 0.2:
        _finding(
            findings,
            fid="GAP-001",
            severity="warning",
            category="fits",
            message=f"Two separate bodies are only {gap:g} mm apart, so they will probably fuse while printing.",
            fix="Leave 0.3–0.5 mm between pieces that have to move, or join them if they belong together.",
        )
        coupon_recommended = True

    floors = metrics.get("thin_floors") or {}
    thinnest = floors.get("min_mm")
    # Ignore specks such as the bottom of engraved text.
    if isinstance(thinnest, (int, float)) and thinnest < floor - 0.01 and float(floors.get("thin_area_mm2") or 0.0) >= 20.0:
        weak = thinnest < floor / 2 - 0.01
        _finding(
            findings,
            fid="FLOOR-001",
            severity="error" if weak else "warning",
            category="walls",
            message=f"Floor or flat section only {thinnest:g} mm thick ({floors['thin_area_mm2']:g} mm² of surface); the {brief['use_case']} minimum for walls is {floor:g} mm.",
            fix=f"Thicken it to at least {floor:g} mm, or confirm that nothing rests on or pulls at it.",
            location=floors.get("spots", [])[:5],
        )
    if str(floors.get("method") or "").endswith("failed"):
        _finding(
            findings,
            fid="FLOOR-002",
            severity="warning",
            category="walls",
            message="Floor thickness could not be measured.",
            fix="Check floor thickness in CAD or in the sliced preview.",
        )

    # 5. Fits
    if _fit_findings(brief, calibration, findings, material_key):
        coupon_recommended = True
    moving_fits = [c for c in brief.get("clearances") or [] if c.get("kind") in {"sliding", "rotating"}]
    if brief.get("moving_parts") and not moving_fits:
        _finding(
            findings,
            fid="MOVE-001",
            severity="warning",
            category="fits",
            message="Moving parts are declared without a sliding or rotating clearance, so their fit was not checked.",
            fix="Add the joint to brief.clearances with kind sliding or rotating and its designed_mm.",
        )
        coupon_recommended = True

    # 6. printlint cross-check
    printlint_summary = None
    if lint_result is not None:
        if lint_result.get("available") is False:
            printlint_summary = {"available": False, "error": lint_result.get("error")}
        elif lint_result.get("error"):
            printlint_summary = {
                "available": True,
                "error": lint_result.get("error"),
                "passed": None,
                "failed_count": 0,
            }
            _finding(
                findings,
                fid="LINT-ERR",
                severity="warning",
                category="printlint",
                message=f"printlint cross-check failed: {lint_result.get('error')}",
                fix="Re-run after repairing the local environment; missing cross-check evidence cannot be counted as a pass.",
                source="printlint",
            )
        elif lint_result.get("available"):
            printlint_summary = {
                "available": True,
                "passed": lint_result.get("passed"),
                "score": lint_result.get("score"),
                "printer_profile": lint_result.get("printer_profile"),
                "material_profile": lint_result.get("material_profile"),
                "material_note": lint_result.get("material_note"),
                "failed_count": len(lint_result.get("failed_findings") or []),
            }
            strict_rules = {"P001", "P002", "P007", "M001"}
            ids = {str(x.get("id", "")) for x in findings}
            skip_rules = set()
            if "MESH-001" in ids:
                skip_rules.add("P001")
            if "MESH-001" in ids or "BED-003" in ids:
                skip_rules.add("P003")
            if ids & {"BED-001", "BED-002"}:
                skip_rules.add("P002")
            if "MESH-004" in ids or "MESH-005" in ids or brief.get("bodies") == metrics.get("body_count"):
                skip_rules.add("P004")
            if "MESH-003" in ids:
                skip_rules.add("P007")
            if any(x in ids for x in ("SUP-001", "SUP-002")) or (
                calibration.get("max_overhang_deg") is not None
            ):
                skip_rules.add("P005")
            arches = metrics.get("overhang") or {}
            if arches.get("small_arch_area_mm2") and not arches.get("area_mm2"):
                skip_rules.add("P005")
            if ids & {"WALL-001", "WALL-002", "FLOOR-001"}:
                skip_rules.add("P006")
            for f in lint_result.get("failed_findings") or []:
                rule = str(f.get("rule") or "")
                if rule in skip_rules:
                    continue
                if rule == "P006" and isinstance(min_mm, (int, float)) and min_mm >= floor - 0.02:
                    continue  # exactly at the minimum, which printlint rounds down
                sev = "error" if (f.get("severity") == "error" and rule in strict_rules) else "warning"
                _finding(
                    findings,
                    fid=f"LINT-{rule}",
                    severity=sev,
                    category="printlint",
                    message=f"printlint {rule}: {f.get('message')}",
                    fix=f.get("fix"),
                    location=f.get("location"),
                    source="printlint",
                )

    # 7. Material settings + estimate
    perimeters, infill_pct = print_settings(brief, preset)
    nozzle = float(brief.get("nozzle_mm", 0.4))
    quantity = int(brief.get("quantity", 1))
    coupon_requested = bool(brief.get("coupon_requested"))

    coupon_g = 0.0
    coupon_time_min = 0.0
    coupon_source: str | None = None
    coupon_est: dict[str, Any] | None = None
    if coupon_requested:
        if slice_result is not None and slice_result.get("coupon_total_g") is not None:
            coupon_g = float(slice_result["coupon_total_g"])
            coupon_time_min = float(slice_result.get("coupon_time_min") or 0.0)
            coupon_source = "sliced"
        else:
            from .coupon import estimate_coupon_material

            coupon_est = estimate_coupon_material(
                material_key, nozzle_mm=nozzle, perimeters=perimeters, infill_pct=infill_pct
            )
            coupon_g = float(coupon_est["total_g"])
            coupon_time_min = float(coupon_est["time_min"])
            coupon_source = "heuristic"

    estimate = estimate_material(
        metrics,
        material_key,
        nozzle_mm=nozzle,
        perimeters=perimeters,
        infill_pct=infill_pct,
        quantity=quantity,
        coupon_requested=coupon_requested,
        coupon_g=coupon_g,
        coupon_time_min=coupon_time_min,
        layer_height_mm=float(brief.get("layer_height_mm") or 0.2),
    )
    wall_saving: dict[str, Any] | None = None
    min_perimeters = int(preset.get("min_perimeters", 1))
    if brief.get("strength"):
        floor_infill = float(preset.get("infill_pct", 15))
        if perimeters < min_perimeters or infill_pct < floor_infill:
            _finding(
                findings,
                fid="STR-001",
                severity="warning",
                category="strength",
                message=(
                    f"Chosen strength '{brief['strength']}' ({perimeters} walls, {infill_pct:g}% infill) is below the "
                    f"{min_perimeters} walls, {floor_infill:g}% suggested for {brief.get('use_case')}."
                ),
                fix="Keep it if the user chose it, and test the part with its real load before relying on it.",
            )
    elif perimeters > min_perimeters and metrics.get("watertight"):
        thinner = estimate_material(
            metrics, material_key, nozzle_mm=nozzle, perimeters=min_perimeters, infill_pct=infill_pct
        )
        saves_g = round(estimate["part_g"] - thinner["part_g"], 2)
        if saves_g >= 0.2:
            wall_saving = {
                "from_perimeters": perimeters,
                "to_perimeters": min_perimeters,
                "saves_g": saves_g,
                "shell_mm": round(min_perimeters * estimate["settings_used"]["line_width_mm"], 2),
                "min_wall_mm": float(preset.get("min_wall_mm", 1.2)),
            }
    price_per_g = brief.get("material_cost_per_g")
    if price_per_g is None:
        cfg_defaults = config.get("defaults") if isinstance(config.get("defaults"), dict) else {}
        try:
            price_per_g = float(cfg_defaults["price_per_g"]) if cfg_defaults.get("price_per_g") is not None else None
        except (TypeError, ValueError):
            price_per_g = None
    material_report: dict[str, Any] = {
        "material": material_key,
        "material_name": material.get("name"),
        "minimize_material": bool(brief.get("minimize_material")),
        "cutout_shape": brief.get("cutout_shape", "organic"),
        "estimated": estimate,
        "coupon": (
            {"requested": True, "source": coupon_source, "grams": round(coupon_g, 2), "time_min": round(coupon_time_min, 1)}
            if coupon_requested
            else {"requested": False}
        ),
        "savings_tips": _savings_tips(metrics, preset, brief, estimate, wall_saving),
        "wall_saving": wall_saving,
        "budget": {
            "max_material_g": brief.get("max_material_g"),
            "max_time_min": brief.get("max_time_min"),
            "max_cost": brief.get("max_cost"),
            "material_cost_per_g": price_per_g,
        },
    }
    if coupon_est is not None:
        material_report["coupon"]["heuristic"] = coupon_est

    measured_g: float | None = None
    measured_time: float | None = None
    job_material_g: float | None = None
    job_time_min: float | None = None
    slice_summary = None
    slice_failed = False
    slice_warnings: list[str] = []
    if slice_result is not None:
        slice_failed = bool(slice_result.get("failed"))
        slice_warnings = list(slice_result.get("warnings") or [])
        measured_g = slice_result.get("total_g")
        measured_time = slice_result.get("time_min")
        if not slice_failed:
            if measured_g is not None:
                job_material_g = round(float(measured_g) * quantity + (coupon_g if coupon_requested else 0.0), 2)
            if measured_time is not None:
                job_time_min = round(float(measured_time) * quantity + (coupon_time_min if coupon_requested else 0.0), 2)
        slice_summary = {
            "backend": slice_result.get("backend"),
            "backend_source": slice_result.get("backend_source"),
            "failed": slice_failed,
            "error": slice_result.get("error"),
            "warnings": slice_warnings,
            "total_g": measured_g,
            "time_min": measured_time,
            "per_copy_g": measured_g,
            "per_copy_time_min": measured_time,
            "job_total_g": job_material_g,
            "job_time_min": job_time_min,
            "quantity": quantity,
            "coupon_g": round(coupon_g, 2) if coupon_requested else 0.0,
            "coupon_time_min": round(coupon_time_min, 2) if coupon_requested else 0.0,
            "artifact_3mf": slice_result.get("artifact_3mf"),
            "artifact_gcode": slice_result.get("artifact_gcode"),
            "supports_enabled": slice_result.get("supports_enabled"),
            "bed_type": slice_result.get("bed_type"),
            "profiles_used": slice_result.get("profiles_used"),
            "settings": slice_result.get("settings"),
            "effective_settings": slice_result.get("effective_settings"),
            "requested_settings": slice_result.get("requested_settings"),
        }
        material_report["sliced"] = {
            "total_g": measured_g,
            "per_copy_g": measured_g,
            "job_total_g": job_material_g,
            "time_min": measured_time,
            "per_copy_time_min": measured_time,
            "job_time_min": job_time_min,
            "quantity": quantity,
            "coupon_g": round(coupon_g, 2) if coupon_requested else 0.0,
            "supports_enabled": slice_result.get("supports_enabled"),
            "scope_note": "total_g/time_min are per one copy from the slicer; job_total_g/job_time_min = per-copy × quantity + coupon.",
        }
        if slice_failed:
            _finding(
                findings,
                fid="SLICE-001",
                severity="error",
                category="slice",
                message=f"Slicing failed: {slice_result.get('error') or 'slicer returned an error'}",
                fix="Check the slicer preset, model validity and slicer log; fix and re-slice.",
            )
        else:
            if slice_warnings:
                _finding(
                    findings,
                    fid="SLICE-002",
                    severity="warning",
                    category="slice",
                    message="Slicer reported warnings: " + "; ".join(slice_warnings[:4]),
                    fix="Inspect the sliced preview/G-code and resolve warnings before printing.",
                )
            missing = []
            if measured_g is None:
                missing.append("material weight")
            if measured_time is None:
                missing.append("print time")
            if missing:
                _finding(
                    findings,
                    fid="SLICE-003",
                    severity="warning",
                    category="slice",
                    message="Slicer did not report " + " or ".join(missing) + "; budget checks cannot rely on the slice.",
                    fix="Check the G-code header/config block or use a slicer that reports totals; remain at CAUTION until verified.",
                )

    # 8. Budget checks against whole-job sliced totals (if sliced) else heuristic
    budget_basis_sliced = slice_result is not None and not slice_failed
    if brief.get("max_material_g"):
        limit = float(brief["max_material_g"])
        if budget_basis_sliced:
            if job_material_g is None:
                _finding(
                    findings,
                    fid="BUD-001",
                    severity="warning",
                    category="material",
                    message=f"Material budget of {limit:g} g could not be verified: the slicer did not report grams.",
                    fix="Check slice output; do not treat an unmeasured budget as passed.",
                )
            elif job_material_g > limit:
                _finding(
                    findings,
                    fid="BUD-001",
                    severity="error",
                    category="material",
                    message=(
                        f"Material budget exceeded (sliced job total): {job_material_g:.1f} g > {limit:g} g "
                        f"({quantity}× {measured_g} g + {coupon_g:.1f} g coupon)."
                    ),
                    fix="Apply savings tips: reduce supports/orientation, use use-case minimum walls, hollow/split the part, or raise the budget after confirming the trade-off.",
                )
        else:
            value = estimate["total_g"]
            if value > limit:
                _finding(
                    findings,
                    fid="BUD-001",
                    severity="warning",
                    category="material",
                    message=f"Material budget exceeded (heuristic estimate): {value:.1f} g > {limit:g} g.",
                    fix="Slice to confirm; apply savings tips without going below use-case floors, or raise the budget after confirming the trade-off.",
                )
    if brief.get("max_time_min"):
        limit_t = float(brief["max_time_min"])
        if budget_basis_sliced:
            if job_time_min is None:
                _finding(
                    findings,
                    fid="BUD-002",
                    severity="warning",
                    category="material",
                    message=f"Time budget of {limit_t:g} min could not be verified: the slicer did not report a print time.",
                    fix="Check the G-code header; do not treat an unmeasured budget as passed.",
                )
            elif job_time_min > limit_t:
                _finding(
                    findings,
                    fid="BUD-002",
                    severity="error",
                    category="material",
                    message=(
                        f"Time budget exceeded (sliced job total): {job_time_min:.1f} min > {limit_t:g} min "
                        f"({quantity}× {measured_time} min + {coupon_time_min:.1f} min coupon)."
                    ),
                    fix="Reduce supports, wall count or infill where the use case permits, or split the print.",
                )
        else:
            value_t = estimate["time_min"]
            if value_t and value_t > limit_t:
                _finding(
                    findings,
                    fid="BUD-002",
                    severity="warning",
                    category="material",
                    message=f"Time budget exceeded (heuristic estimate): {value_t:.1f} min > {limit_t:g} min.",
                    fix="Slice to confirm; reduce supports/walls where the use case permits.",
                )
    if brief.get("max_cost"):
        limit_c = float(brief["max_cost"])
        if price_per_g is None:
            _finding(
                findings,
                fid="BUD-003",
                severity="warning",
                category="material",
                message="Cost budget could not be verified: no filament price per gram is configured.",
                fix="Set brief.material_cost_per_g or config defaults.price_per_g, then re-verify; do not treat an unmeasured budget as passed.",
            )
        else:
            if budget_basis_sliced:
                grams_for_cost = job_material_g
                cost_sev = "error"
            else:
                grams_for_cost = estimate["total_g"]
                cost_sev = "warning"
            if grams_for_cost is None:
                _finding(
                    findings,
                    fid="BUD-004",
                    severity="warning",
                    category="material",
                    message=f"Cost budget of {limit_c:g} could not be verified: material weight is unknown.",
                    fix="Re-slice or check G-code totals.",
                )
            else:
                cost = round(float(grams_for_cost) * float(price_per_g), 2)
                material_report["budget"]["estimated_cost"] = cost
                if cost > limit_c:
                    _finding(
                        findings,
                        fid="BUD-004",
                        severity=cost_sev,
                        category="material",
                        message=f"Cost budget exceeded: {cost:.2f} > {limit_c:g} ({grams_for_cost:.1f} g × {float(price_per_g):g}/g).",
                        fix="Reduce material/supports or raise the cost budget after confirming the trade-off.",
                    )

    # 9. Verdict, with what the assembled parts and earlier prints show
    findings.extend(extra_findings or [])
    if slice_result is not None and not slice_failed and slice_result.get("supports_enabled"):
        # Approved supports that are really in the print file are a cost, not an open problem.
        for f in findings:
            if f["id"] in {"SUP-001", "LINT-P007"} and f["severity"] == "warning":
                f["severity"] = "info"
    has_error = any(f["severity"] == "error" for f in findings)
    has_warning = any(f["severity"] == "warning" for f in findings)
    if has_error:
        verdict = TIER_FAIL
    elif any(f["severity"] == "decision" for f in findings):
        verdict = TIER_SUPPORTS
    elif slice_result is not None and not slice_failed:
        verdict = TIER_CAUTION if (has_warning or safety_gate or slice_warnings) else TIER_READY
    elif safety_gate:
        verdict = TIER_CAUTION
    elif has_warning:
        verdict = TIER_CAUTION
    else:
        verdict = TIER_PASS

    if safety_gate and verdict == TIER_READY:
        verdict = TIER_CAUTION

    # Coupon recommendation heuristics
    coupon_reasons: list[str] = []
    if coupon_recommended:
        coupon_reasons.append("Fit, strength, heat or thin-wall uncertainty detected; a small test coupon is cheaper than a failed full print.")
    if not calibration.get("clearance_mm") and brief.get("use_case") in {"dirty-workshop", "mechanical-load", "food-contact", "child-toy"}:
        coupon_reasons.append("No calibrated fits recorded for this printer/material.")
    if brief.get("use_case") in {"dirty-workshop", "mechanical-load"} and not slice_result and not calibration.get("clearance_mm"):
        coupon_reasons.append("No fit calibration or slice measurements exist for this material/use case yet.")
    if brief.get("clearances") and not calibration.get("clearance_mm"):
        coupon_reasons.append("Clearances are declared but printer calibration is unknown.")

    return {
        "verdict": verdict,
        "safety_gate": safety_gate,
        "material": material_key,
        "material_auto_selected": auto_material,
        "material_report": material_report,
        "slice": slice_summary,
        "lint": printlint_summary,
        "calibration": {
            "clearance_mm": calibration.get("clearance_mm") or {},
            "max_overhang_deg": calibration.get("max_overhang_deg"),
            "flow_multiplier": calibration.get("flow_multiplier"),
            "shrinkage_pct": calibration.get("shrinkage_pct"),
            "note": "clearance/overhang/flow calibrations affect checks and slicing; shrinkage_pct is recorded for reference and is not auto-applied.",
        },
        "findings": findings,
        "counts": {
            "errors": sum(1 for f in findings if f["severity"] == "error"),
            "decisions": sum(1 for f in findings if f["severity"] == "decision"),
            "warnings": sum(1 for f in findings if f["severity"] == "warning"),
            "info": sum(1 for f in findings if f["severity"] == "info"),
            "gates": sum(1 for f in findings if f["severity"] == "gate"),
        },
        "coupon": {
            "recommended": bool(coupon_reasons),
            "reasons": coupon_reasons,
        },
    }
