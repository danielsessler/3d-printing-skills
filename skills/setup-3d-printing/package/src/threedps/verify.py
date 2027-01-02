"""Orchestration: load model -> measure -> cross-check -> optional slice -> evaluate -> report."""

from __future__ import annotations

import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__, outcomes
from .brief import apply_config_defaults, normalize_brief
from .data import material_info, normalize_material_key, recommend_material, use_case_info
from .hollow import suggest_hollow
from .lint import run_printlint
from .mesh import analyze_mesh, load_mesh
from .preview import render_preview_svg
from .report import REPORT_NAME, build_improvements, compare, load_previous, snapshot
from .rules import evaluate, print_settings
from .slicers import bed_exclusions, clean_generated_outputs, slice_model
from .split import suggest_split
from .timeline import update_timeline


def resolve_context(brief: dict[str, Any]) -> dict[str, Any]:
    preset = use_case_info(brief["use_case"])
    material_key = brief.get("material") or recommend_material(brief)
    try:
        material_key = normalize_material_key(material_key) or "pla"
    except ValueError:
        material_key = "pla"
    material = material_info(material_key) or material_info("pla") or {}
    return {"preset": preset, "material_key": material_key, "material": material}


def overhang_limit_deg(brief: dict[str, Any], material: dict[str, Any]) -> float:
    """Steepest overhang printed without supports: calibrated when known, else by material."""
    calibrated = (brief.get("calibration_overrides") or {}).get("max_overhang_deg")
    return float(material.get("max_overhang_deg", 45.0) if calibrated is None else calibrated)


def slice_options(brief: dict[str, Any], config: dict[str, Any], *, supports: bool) -> dict[str, Any]:
    """Arguments for slice_model that follow from the brief and the workshop."""
    context = resolve_context(brief)
    preset = context["preset"]
    perimeters, infill_pct = print_settings(brief, preset)
    slicer = config.get("slicer") if isinstance(config.get("slicer"), dict) else {}
    return {
        "config": config,
        "material_key": context["material_key"],
        "printer_name": brief.get("printer"),
        "nozzle_mm": float(brief.get("nozzle_mm") or 0.4),
        "layer_height_mm": float(brief.get("layer_height_mm") or 0.2),
        "supports_enabled": supports,
        "perimeters": perimeters,
        "infill_pct": infill_pct,
        "infill_pattern": preset.get("infill_pattern"),
        "bed_type": slicer.get("bed_type"),
        "overhang_limit_deg": overhang_limit_deg(brief, context["material"]),
        "flow_multiplier": float((brief.get("calibration_overrides") or {}).get("flow_multiplier") or 1.0),
    }


def slice_together(
    models: list[Path], brief: dict[str, Any], config: dict[str, Any], out_dir: Path, *, supports: bool, backend: str | None, timeout: int
) -> str | None:
    """One print file with all pieces, already checked one by one. None when the slicer cannot do it."""
    from . import paths as pths

    prepared = apply_config_defaults(brief if "_explicit_fields" in brief else normalize_brief(brief), config)
    pths.prepare_output_dir(out_dir)
    with tempfile.TemporaryDirectory(prefix="3dps-pieces-") as tmp:
        files = {}
        for model in dict.fromkeys(models):
            files[model] = Path(tmp) / str(len(files)) / f"{model.stem}.stl"
            files[model].parent.mkdir()
            load_mesh(model).export(str(files[model]))
        first, *rest = (files[m] for m in models)
        result = slice_model(
            first,
            out_dir,
            backend=backend or prepared.get("slicer") or "auto",
            timeout=timeout,
            more=rest,
            **slice_options(prepared, config, supports=supports),
        )
    return result.get("artifact_3mf") if result.get("available") and not result.get("failed") else None


# Bambu Studio placed parts 3 mm from a blocked area and refused them at 2 mm.
_BLOCKED_AREA_MARGIN_MM = 2.5


def _clears_blocked_areas(mesh, bed: list[float], blocked: list[list[tuple[float, float]]]) -> bool:
    """Whether the footprint fits somewhere on the bed, as is or turned 90°, clear of blocked areas."""
    from itertools import product

    from shapely import affinity
    from shapely.geometry import MultiPoint, Polygon, box

    areas = [box(*Polygon(points).bounds).buffer(_BLOCKED_AREA_MARGIN_MM, join_style="mitre") for points in blocked]
    outline = MultiPoint(mesh.vertices[:, :2]).convex_hull
    for shape in (outline, affinity.rotate(outline, 90)):
        x0, y0, x1, y1 = shape.bounds
        free = (bed[0] - (x1 - x0), bed[1] - (y1 - y0))
        if min(free) < -0.05:
            continue
        options = [
            [v for v in {0.0, free[axis] / 2, free[axis], *(b.bounds[axis + 2] for b in areas)} if v <= free[axis] + 0.05]
            for axis in (0, 1)
        ]
        for x, y in product(*options):
            placed = affinity.translate(shape, x - x0, y - y0)
            if all(placed.intersection(area).area < 0.01 for area in areas):
                return True
    return False


def verify_model(
    path: str | Path,
    brief: dict[str, Any],
    config: dict[str, Any] | None = None,
    *,
    out_dir: str | Path | None = None,
    preview: bool = False,
    renders: bool = False,
    slice_enabled: bool = True,
    slicer_backend: str | None = None,
    timeout: int = 180,
    assembly: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run the full verification pipeline and write one report.json (+ optional pictures)."""
    from . import paths as pths

    config = config if config is not None else pths.load_config()
    file_path = Path(path).resolve()
    if "_explicit_fields" in brief:
        prepared = brief
    else:
        prepared = normalize_brief(brief)
    effective_brief = apply_config_defaults(prepared, config)
    for joint in (assembly or {}).get("joints", []):
        if joint["measured"]:
            effective_brief["clearances"][joint["index"]]["model_mm"] = joint["measured"]["gap_mm"]
    ctx = resolve_context(effective_brief)
    preset = ctx["preset"]
    material_key = ctx["material_key"]
    material = ctx["material"]
    calibration = effective_brief.get("calibration_overrides") or {}
    bed = effective_brief.get("bed_mm") or [220.0, 220.0, 250.0]
    nozzle = float(effective_brief.get("nozzle_mm") or 0.4)
    layer_height = float(effective_brief.get("layer_height_mm") or 0.2)

    overhang_limit = overhang_limit_deg(effective_brief, material)

    min_wall = max(float(preset.get("min_wall_mm", 1.2)), nozzle)

    out = pths.prepare_output_dir(Path(out_dir) if out_dir else pths.default_output_dir(file_path))
    # Print files from an earlier run must not survive a run that does not slice.
    for folder in (out, out / "coupon"):
        clean_generated_outputs(folder)

    mesh = load_mesh(file_path)
    metrics = analyze_mesh(
        mesh,
        overhang_limit_deg=overhang_limit,
        nozzle_mm=nozzle,
        min_wall_mm=min_wall,
        bed_mm=bed,
    )
    metrics["unitless_format"] = file_path.suffix.lower() in {".stl", ".obj", ".ply"}
    # Reading the preset takes a moment, so only for parts big enough to be affected.
    if metrics["fits_bed_current"] and min(mesh.extents[0] / bed[0], mesh.extents[1] / bed[1]) > 0.5:
        blocked = bed_exclusions(config, effective_brief.get("printer"))
        metrics["clears_blocked_bed_area"] = not blocked or _clears_blocked_areas(mesh, bed, blocked)
    split = suggest_split(mesh, overhang_limit_deg=overhang_limit, bed_mm=metrics["bed_mm"])
    split_pieces = split.pop("meshes") if split else None
    metrics["split_suggestion"] = split

    learned: list[dict[str, Any]] = []
    learned_error = None
    try:
        records = outcomes.load_records()
    except ValueError as exc:
        records, learned_error = [], str(exc)
    now = outcomes.conditions(effective_brief, metrics, material_key, print_settings(effective_brief, preset))
    if records:
        gaps = outcomes.learned_clearances(records, now)
        # A value the user calibrated on purpose goes first.
        known = dict(calibration.get("clearance_mm") or {})
        calibration = effective_brief["calibration_overrides"] = {**calibration, "clearance_mm": {**gaps, **known}}
        learned = outcomes.lessons(records, now, [c for c in effective_brief["clearances"] if c.get("kind") not in known])

    previous = load_previous(out, file_path)

    # Anything changed while loading is sliced/linted from the exact normalized mm mesh
    # we measured (sliver removal, STEP conversion, 3MF unit scaling, OBJ seam merge, PLY support).
    temp_stl: Path | None = None
    if file_path.suffix.lower() != ".stl" or mesh.metadata.get("slivers_removed"):
        tmp = tempfile.NamedTemporaryFile(suffix=".stl", prefix="3dps-normalized-", delete=False)
        tmp.close()
        temp_stl = Path(tmp.name)
        try:
            mesh.export(str(temp_stl))
        except Exception:
            try:
                temp_stl.unlink()
            except OSError:
                pass
            raise
    tool_path = temp_stl or file_path

    overhang_area = float((metrics.get("overhang") or {}).get("area_mm2") or 0.0)
    needs_supports = overhang_area > 1.0
    supports_enabled = bool(effective_brief.get("supports_allowed")) and needs_supports
    undecided = needs_supports and effective_brief.get("supports_allowed") is None

    try:
        lint_result = run_printlint(
            tool_path,
            printer=effective_brief.get("printer"),
            material=material_key,
            nozzle_mm=nozzle,
            layer_height_mm=layer_height,
            bed_mm=bed,
            supports=supports_enabled or undecided,
        )

        slice_result: dict[str, Any] | None = None
        slice_attempt: dict[str, Any] | None = None
        if slice_enabled and undecided:
            # Without supports the print file would fail, and supports need the user's consent.
            slice_attempt = {"available": False, "error": "the part needs supports and the user has not decided about them yet"}
        elif slice_enabled:
            options = slice_options(effective_brief, config, supports=supports_enabled)
            backend = slicer_backend or effective_brief.get("slicer") or "auto"
            raw_slice = slice_model(
                tool_path,
                out,
                backend=backend,
                timeout=timeout,
                **options,
            )
            if raw_slice.get("available", True):
                slice_result = raw_slice
                slice_attempt = {
                    "available": True,
                    "backend": raw_slice.get("backend"),
                    "backend_source": raw_slice.get("backend_source"),
                }
            else:
                slice_attempt = {
                    "available": False,
                    "backend": raw_slice.get("backend"),
                    "backend_source": raw_slice.get("backend_source"),
                    "error": raw_slice.get("error"),
                }

            # If a coupon was requested, slice the actual generated coupon so its
            # material/time counts toward the whole-job totals and budget.
            if (
                effective_brief.get("coupon_requested")
                and slice_result is not None
                and not slice_result.get("failed")
            ):
                from .coupon import generate_coupon

                coupon_stl = generate_coupon(out / "coupon.stl", legend=False)["file"]
                coupon_res = slice_model(
                    coupon_stl,
                    out / "coupon",
                    backend=backend,
                    timeout=timeout,
                    **{**options, "supports_enabled": False},
                )
                slice_result["coupon_slice"] = {
                    "available": coupon_res.get("available"),
                    "failed": coupon_res.get("failed"),
                    "error": coupon_res.get("error"),
                    "total_g": coupon_res.get("total_g"),
                    "time_min": coupon_res.get("time_min"),
                    "artifact_3mf": coupon_res.get("artifact_3mf"),
                    "artifact_gcode": coupon_res.get("artifact_gcode"),
                }
                if coupon_res.get("available", True) and not coupon_res.get("failed"):
                    if coupon_res.get("total_g") is not None:
                        slice_result["coupon_total_g"] = coupon_res["total_g"]
                    if coupon_res.get("time_min") is not None:
                        slice_result["coupon_time_min"] = coupon_res["time_min"]
        else:
            slice_attempt = {"available": False, "error": "slicing disabled for this run"}
    finally:
        if temp_stl is not None:
            try:
                temp_stl.unlink()
            except OSError:
                pass

    evaluation = evaluate(
        effective_brief,
        metrics,
        config=config,
        lint_result=lint_result,
        slice_result=slice_result,
        extra_findings=[*(assembly or {}).get("findings", []), *outcomes.as_findings(learned)],
    )

    estimated = evaluation["material_report"]["estimated"]
    settings = estimated["settings_used"]
    metrics["hollow_suggestion"] = suggest_hollow(
        mesh,
        wall_mm=max(settings["perimeters"] * settings["line_width_mm"], min_wall),
        infill_pct=settings["infill_pct"],
        density_g_cm3=estimated["density_g_cm3"],
        part_g=estimated["part_g"],
    )

    preview_path: Path | None = None
    if preview:
        markers = (metrics.get("overhang") or {}).get("spots", [])[:8] + (metrics.get("thin_walls") or {}).get("spots", [])[:8]
        preview_path = render_preview_svg(
            mesh,
            out / "preview.svg",
            title=f"{effective_brief.get('name') or file_path.stem}",
            overhang_limit_deg=overhang_limit,
            markers=markers,
        )
    elif previous is not None:
        (out / "preview.svg").unlink(missing_ok=True)

    brief_for_report = {k: v for k, v in effective_brief.items() if not str(k).startswith("_")}
    report: dict[str, Any] = {
        "tool": "3dps",
        "version": __version__,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "file": str(file_path),
        "brief": brief_for_report,
        "verdict": evaluation["verdict"],
        "safety_gate": evaluation["safety_gate"],
        "material": evaluation["material"],
        "material_auto_selected": evaluation["material_auto_selected"],
        "material_report": evaluation["material_report"],
        "calibration": evaluation.get("calibration"),
        "metrics": metrics,
        "lint": evaluation["lint"],
        "slice": evaluation["slice"],
        "slice_attempt": slice_attempt,
        "findings": evaluation["findings"],
        "counts": evaluation["counts"],
        "coupon": evaluation["coupon"],
        "assembly": assembly,
        "learned": learned,
        "learned_error": learned_error,
        "preview": str(preview_path) if preview_path else None,
        "report_path": str(out / REPORT_NAME),
    }
    if slice_result is not None and slice_result.get("coupon_slice"):
        report["coupon"]["slice"] = slice_result["coupon_slice"]

    mode = pths.improvement_mode(config) or "ask"
    current = snapshot(report)
    first = current
    since_last = since_first = None
    if previous is not None:
        since_last = compare(previous["snapshot"], current)
        first = previous.get("first_run") or previous["snapshot"]
        if first["estimated_g"] is None:
            # Start counting savings from the first version with a valid solid.
            first = current
        elif first["timestamp"] != previous["snapshot"]["timestamp"]:
            since_first = compare(first, current)
    report["improvement_mode"] = mode
    report["improvements"] = build_improvements(report, mode)
    report["changes"] = {"since_last": since_last, "since_first": since_first}
    report["snapshot"] = current
    report["first_run"] = first

    report["renders"] = None
    if renders:
        try:
            report["renders"] = update_timeline(
                out,
                mesh,
                current,
                name=str(effective_brief.get("name") or file_path.stem),
                overhang_limit_deg=overhang_limit,
                continues=previous is not None,
                split_pieces=split_pieces,
            )
        except Exception as exc:
            # Pictures are an aid; a drawing problem must not hide the verdict.
            report["renders_error"] = str(exc)

    (out / REPORT_NAME).write_text(json.dumps(report, indent=2) + "\n")
    return report
