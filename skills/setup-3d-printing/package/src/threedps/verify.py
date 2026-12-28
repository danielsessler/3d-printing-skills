"""Orchestration: load model -> measure -> cross-check -> optional slice -> evaluate -> reports."""

from __future__ import annotations

import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__
from .brief import apply_config_defaults, normalize_brief
from .data import material_info, normalize_material_key, use_case_info
from .lint import run_printlint
from .mesh import analyze_mesh, load_mesh
from .preview import render_preview_svg
from .rules import evaluate
from .slicers import slice_model


def _resolve_context(brief: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    preset = use_case_info(brief["use_case"])
    material_key = brief.get("material") or (preset.get("material_preferences") or ["pla"])[0]
    try:
        material_key = normalize_material_key(material_key) or "pla"
    except ValueError:
        material_key = "pla"
    material = material_info(material_key) or material_info("pla") or {}
    return {"preset": preset, "material_key": material_key, "material": material}


def verify_model(
    path: str | Path,
    brief: dict[str, Any],
    config: dict[str, Any] | None = None,
    *,
    out_dir: str | Path | None = None,
    preview: bool = True,
    slice_enabled: bool = True,
    slicer_backend: str | None = None,
    timeout: int = 180,
) -> dict[str, Any]:
    """Run the full verification pipeline and write JSON + Markdown (+ SVG) reports."""
    from . import paths as pths

    config = config if config is not None else pths.load_config()
    file_path = Path(path).resolve()
    if "_explicit_fields" in brief:
        prepared = brief
    else:
        prepared = normalize_brief(brief)
    effective_brief = apply_config_defaults(prepared, config)
    ctx = _resolve_context(effective_brief, config)
    preset = ctx["preset"]
    material_key = ctx["material_key"]
    material = ctx["material"]
    calibration = effective_brief.get("calibration_overrides") or {}
    bed = effective_brief.get("bed_mm") or [220.0, 220.0, 250.0]
    nozzle = float(effective_brief.get("nozzle_mm") or 0.4)
    layer_height = float(effective_brief.get("layer_height_mm") or 0.2)

    overhang_limit = calibration.get("max_overhang_deg")
    if overhang_limit is None:
        overhang_limit = material.get("max_overhang_deg", 45.0)
    overhang_limit = float(overhang_limit)
    flow_multiplier = float(calibration.get("flow_multiplier") or 1.0)

    min_wall = max(float(preset.get("min_wall_mm", 1.2)), nozzle)

    mesh = load_mesh(file_path)
    metrics = analyze_mesh(
        mesh,
        overhang_limit_deg=overhang_limit,
        nozzle_mm=nozzle,
        min_wall_mm=min_wall,
        bed_mm=bed,
    )

    out = Path(out_dir) if out_dir else file_path.parent / f"{file_path.stem}.verify"
    out.mkdir(parents=True, exist_ok=True)

    # All non-STL formats are sliced/linted from the exact normalized mm mesh we
    # measured (STEP conversion, 3MF unit scaling, OBJ seam merge, PLY support).
    temp_stl: Path | None = None
    if file_path.suffix.lower() != ".stl":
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

    try:
        lint_result = run_printlint(
            tool_path,
            printer=effective_brief.get("printer"),
            material=material_key,
            nozzle_mm=nozzle,
            layer_height_mm=layer_height,
            bed_mm=bed,
        )

        slice_result: dict[str, Any] | None = None
        slice_attempt: dict[str, Any] | None = None
        if slice_enabled:
            overhang_area = float((metrics.get("overhang") or {}).get("area_mm2") or 0.0)
            supports_enabled = bool(effective_brief.get("supports_allowed")) and overhang_area > 1.0
            perimeters = int(preset.get("recommended_perimeters", preset.get("min_perimeters", 2)))
            if effective_brief.get("efficiency_priority") in {"material", "time"}:
                perimeters = int(preset.get("min_perimeters", perimeters))
            perimeters = max(perimeters, int(preset.get("min_perimeters", 1)))
            infill_pct = float(preset.get("infill_pct", 15))
            backend = slicer_backend or effective_brief.get("slicer") or "auto"
            cfg_slicer = config.get("slicer") if isinstance(config.get("slicer"), dict) else {}
            raw_slice = slice_model(
                tool_path,
                out,
                backend=backend,
                config=config,
                material_key=material_key,
                printer_name=effective_brief.get("printer"),
                nozzle_mm=nozzle,
                layer_height_mm=layer_height,
                supports_enabled=supports_enabled,
                perimeters=perimeters,
                infill_pct=infill_pct,
                infill_pattern=preset.get("infill_pattern"),
                bed_type=cfg_slicer.get("bed_type"),
                overhang_limit_deg=overhang_limit,
                flow_multiplier=flow_multiplier,
                timeout=timeout,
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

                coupon_stl = generate_coupon(out / "coupon.stl")["file"]
                coupon_res = slice_model(
                    coupon_stl,
                    out / "coupon",
                    backend=backend,
                    config=config,
                    material_key=material_key,
                    printer_name=effective_brief.get("printer"),
                    nozzle_mm=nozzle,
                    layer_height_mm=layer_height,
                    supports_enabled=False,
                    perimeters=perimeters,
                    infill_pct=infill_pct,
                    infill_pattern=preset.get("infill_pattern"),
                    bed_type=cfg_slicer.get("bed_type"),
                    overhang_limit_deg=overhang_limit,
                    flow_multiplier=flow_multiplier,
                    timeout=timeout,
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
        "preview": str(preview_path) if preview_path else None,
        "reports": {},
    }
    if slice_result is not None and slice_result.get("coupon_slice"):
        report["coupon"]["slice"] = slice_result["coupon_slice"]

    from .report import render_markdown

    json_path = out / "verify-report.json"
    md_path = out / "verify-report.md"
    report["reports"] = {"json": str(json_path), "markdown": str(md_path)}
    json_path.write_text(json.dumps(report, indent=2) + "\n")
    md_path.write_text(render_markdown(report))
    return report
