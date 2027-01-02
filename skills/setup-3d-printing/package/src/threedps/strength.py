"""What each strength level costs for one part, so the user can choose with real numbers."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from .brief import apply_config_defaults, normalize_brief
from .data import STRENGTHS
from .mesh import analyze_mesh, load_mesh
from .rules import estimate_material, print_settings
from .slicers import slice_model


def compare_strengths(
    path: str | Path,
    brief: dict[str, Any],
    config: dict[str, Any],
    *,
    slice_enabled: bool = True,
    slicer_backend: str | None = None,
    timeout: int = 180,
) -> dict[str, Any]:
    """Grams and minutes per copy at every strength. Writes nothing beside the model.

    Uses slices when all of them work and estimates otherwise, never a mix.
    """
    from .verify import overhang_limit_deg, resolve_context

    prepared = brief if "_explicit_fields" in brief else normalize_brief(brief)
    effective = apply_config_defaults(prepared, config)
    context = resolve_context(effective)
    preset, material_key = context["preset"], context["material_key"]
    limit = overhang_limit_deg(effective, context["material"])
    nozzle, layer = float(effective["nozzle_mm"]), float(effective["layer_height_mm"])
    mesh = load_mesh(path)
    metrics = analyze_mesh(mesh, overhang_limit_deg=limit, nozzle_mm=nozzle)
    supports = bool(effective.get("supports_allowed")) and float(metrics["overhang"]["area_mm2"]) > 1.0
    slicer = config.get("slicer") if isinstance(config.get("slicer"), dict) else {}

    levels = [{"strength": name, "perimeters": walls, "infill_pct": infill} for name, (walls, infill) in STRENGTHS.items()]
    problem = None if slice_enabled else "slicing disabled for this run"
    with tempfile.TemporaryDirectory(prefix="3dps-strength-") as tmp:
        stl = Path(tmp) / "part.stl"
        mesh.export(str(stl))
        for level in levels if slice_enabled else []:
            result = slice_model(
                stl,
                Path(tmp) / level["strength"],
                backend=slicer_backend or effective.get("slicer") or "auto",
                config=config,
                material_key=material_key,
                printer_name=effective.get("printer"),
                nozzle_mm=nozzle,
                layer_height_mm=layer,
                supports_enabled=supports,
                perimeters=level["perimeters"],
                infill_pct=level["infill_pct"],
                infill_pattern=preset.get("infill_pattern"),
                bed_type=slicer.get("bed_type"),
                overhang_limit_deg=limit,
                flow_multiplier=float((effective.get("calibration_overrides") or {}).get("flow_multiplier") or 1.0),
                timeout=timeout,
            )
            if not result.get("available", True) or result.get("failed") or result.get("total_g") is None:
                problem = result.get("error") or "the slicer reported no weight"
                break
            level["grams"], level["minutes"] = result["total_g"], result.get("time_min")
    if problem:
        for level in levels:
            estimate = estimate_material(
                metrics,
                material_key,
                nozzle_mm=nozzle,
                perimeters=level["perimeters"],
                infill_pct=level["infill_pct"],
                layer_height_mm=layer,
            )
            level["grams"], level["minutes"] = estimate["per_unit_g"], estimate["per_unit_time_min"]
    return {
        "basis": "estimated" if problem else "sliced",
        "not_sliced": problem,
        "use_case": effective["use_case"],
        "material": material_key,
        "current": dict(zip(("perimeters", "infill_pct"), print_settings(effective, preset))),
        "levels": levels,
    }


def add_strengths(results: list[tuple[dict[str, Any], int]]) -> dict[str, Any]:
    """Sum over the pieces of a part, each with its number of copies."""
    first = results[0][0]
    if len(results) == 1 and results[0][1] == 1:
        return first
    if len({r["basis"] for r, _ in results}) > 1:
        raise ValueError("Some pieces could not be sliced; run again with --no-slice to compare estimates")
    levels = []
    for i, level in enumerate(first["levels"]):
        minutes = [r["levels"][i]["minutes"] for r, _ in results]
        levels.append(
            {
                **level,
                "grams": sum(r["levels"][i]["grams"] * n for r, n in results),
                "minutes": None if None in minutes else sum(m * n for m, (_, n) in zip(minutes, results)),
            }
        )
    return {**first, "levels": levels, "pieces": sum(n for _, n in results)}


def render_strengths(result: dict[str, Any]) -> str:
    current = result["current"]
    scope = f"for all {result['pieces']} pieces" if result.get("pieces") else "per copy"
    lines = [f"Strength options {scope} [{result['basis']}] · {result['material']} · {result['use_case']}"]
    for level in result["levels"]:
        same = level["perimeters"] == current["perimeters"] and level["infill_pct"] == current["infill_pct"]
        if result["basis"] == "estimated":
            minutes = ""  # too coarse to tell the levels apart
        else:
            minutes = ", unknown time" if level["minutes"] is None else f", {level['minutes']:.0f} min"
        lines.append(
            f"  {level['strength']:7s} {level['perimeters']} walls, {level['infill_pct']:g}% infill: "
            f"{level['grams']:.1f} g{minutes}{'  ← current' if same else ''}"
        )
    if not any("current" in line for line in lines):
        lines.append(f"  Current setting: {current['perimeters']} walls, {current['infill_pct']:g}% infill (from the use case)")
    if result["not_sliced"]:
        lines.append(f"Weights are usually within 15%; only a slice can compare the times. Not sliced: {result['not_sliced']}")
    return "\n".join(lines)
