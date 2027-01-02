"""Run-to-run comparison, improvement list and the short terminal summary."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

REPORT_NAME = "report.json"

# Geometry/placement fixes an agent may make in the parametric source without
# asking when the user chose "auto". Anything that changes material, fits,
# intended bodies, budgets, supports consent or strength always needs the user.
_AUTO_FIXABLE = {
    "MESH-001", "MESH-003", "BED-001", "BED-003", "BED-004", "BED-005",
    "WALL-001", "WALL-002", "FLOOR-001",
    "LINT-P001", "LINT-P003", "LINT-P006", "LINT-P007",
}
# These fixes may reorient the part, which changes strength across layers.
_ORIENTATION_FIXES = {"BED-004", "BED-005"}
BUDGET_FIELDS = ("max_material_g", "max_time_min", "max_cost")
_SEVERITY_ORDER = {"error": 0, "decision": 1, "gate": 2, "warning": 3, "info": 4}
_KINDS = {"error": "must_fix", "decision": "decide", "warning": "improve"}


def load_previous(out_dir: Path, file_path: Path) -> dict[str, Any] | None:
    """Last saved report for this exact model file, or None."""
    try:
        data = json.loads((out_dir / REPORT_NAME).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("file") != str(file_path):
        return None
    return data if isinstance(data.get("snapshot"), dict) else None


def snapshot(report: dict[str, Any]) -> dict[str, Any]:
    """Small per-copy record of a run, used for later comparisons."""
    brief = report["brief"]
    material = report["material_report"]
    estimated = material["estimated"]
    sliced = material.get("sliced") or {}
    slice_ok = bool(report.get("slice")) and not report["slice"].get("failed")
    # Volume of an open mesh is meaningless, so its grams must not count as savings.
    solid = bool(report["metrics"].get("watertight"))
    return {
        "timestamp": report["timestamp"],
        "verdict": report["verdict"],
        "estimated_g": estimated["per_unit_g"] if solid else None,
        "estimated_min": estimated["per_unit_time_min"] if solid else None,
        "sliced_g": sliced.get("per_copy_g") if slice_ok else None,
        "sliced_min": sliced.get("per_copy_time_min") if slice_ok else None,
        "settings": {
            "material": report["material"],
            "use_case": brief.get("use_case"),
            "printer": brief.get("printer"),
            "nozzle_mm": brief.get("nozzle_mm"),
            "layer_height_mm": brief.get("layer_height_mm"),
            "supports_allowed": brief.get("supports_allowed"),
            "perimeters": estimated["settings_used"]["perimeters"],
            "infill_pct": estimated["settings_used"]["infill_pct"],
            "slicer": report["slice"].get("backend") if slice_ok else None,
        },
        "issues": {
            f["id"]: f["message"] for f in report["findings"] if f["severity"] in _KINDS
        },
    }


def compare(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Per-copy difference between two snapshots. Never mixes sliced and estimated grams."""
    basis = next(
        (b for b in ("sliced", "estimated") if before.get(f"{b}_g") is not None and after.get(f"{b}_g") is not None),
        None,
    )
    result: dict[str, Any] = {"verdict_before": before["verdict"], "basis": basis}
    if basis:
        g0, g1 = float(before[f"{basis}_g"]), float(after[f"{basis}_g"])
        result.update(
            from_g=g0,
            to_g=g1,
            saved_g=round(g0 - g1, 2),
            saved_pct=round((g0 - g1) / g0 * 100, 1) if g0 > 0 else None,
        )
        t0, t1 = before.get(f"{basis}_min"), after.get(f"{basis}_min")
        if t0 is not None and t1 is not None:
            result["saved_min"] = round(float(t0) - float(t1), 1)
    old, new = before["issues"], after["issues"]
    # A slicer issue is only resolved if this run sliced again.
    resliced = after["sliced_g"] is not None
    result["resolved"] = {
        k: v for k, v in old.items() if k not in new and (resliced or not k.startswith("SLICE-"))
    }
    result["new_issues"] = {k: v for k, v in new.items() if k not in old}
    result["settings_changed"] = {
        k: [before["settings"].get(k), v]
        for k, v in after["settings"].items()
        if before["settings"].get(k) != v and not (k == "slicer" and basis != "sliced")
    }
    return result


def _split_item(split: dict[str, Any], density: float, loaded: bool) -> dict[str, Any]:
    cut = f"Cut at {split['axis']}={split['position_mm']:g} mm into {len(split['pieces'])} pieces"
    if split["needed_to_fit_bed"]:
        issue = f"{cut} so each fits the bed; {split['problem_area_split_mm2']:g} mm² would still need support."
    else:
        issue = (
            f"{cut}: area needing support or sagging drops from {split['problem_area_now_mm2']:g} to "
            f"{split['problem_area_split_mm2']:g} mm² (best single-piece orientation with enough bed contact: {split['problem_area_best_whole_mm2']:g} mm²)."
        )
    action = (
        f"Print the pieces separately, then screw or glue them at the {split['joint_area_mm2']:g} mm² joint; "
        "add alignment pins. Costs assembly work and a visible seam."
    )
    if loaded:
        action += " The part carries load: prefer screws, keep the joint out of the load path and load-test it."
    return {
        "id": "SPLIT",
        "kind": "improve",
        "issue": issue,
        "action": action,
        "saves_g": round(split["support_volume_saved_mm3"] * density / 1000.0, 2) or None,
        "needs_user": True,
    }


def _hollow_item(hollow: dict[str, Any], loaded: bool) -> dict[str, Any]:
    region = hollow["regions"][0]
    spans = ", ".join(
        f"{axis} {low:g}–{high:g}" for axis, low, high in zip("xyz", region["from_mm"], region["to_mm"])
    )
    more = f" and {len(hollow['regions']) - 1} more region(s)" if len(hollow["regions"]) > 1 else ""
    action = (
        f"Hollow it with at least {hollow['wall_mm']:g} mm walls. Open the pocket upwards or on a hidden side, "
        "or give it a sloped roof, so it needs no supports. Less stiff than infill."
    )
    if loaded:
        action += " The part carries load: keep ribs along the load path and load-test it."
    return {
        "id": "HOLLOW",
        "kind": "saving",
        "issue": f"Thick interior at {spans} mm{more}: a cavity would use less plastic than the infill there.",
        "action": action,
        "saves_g": hollow["saves_g"],
        "needs_user": True,
    }


def build_improvements(report: dict[str, Any], mode: str) -> list[dict[str, Any]]:
    """Open issues and savings, most important first, each marked auto or ask."""
    loaded = report["brief"].get("load") in {"static", "dynamic", "impact"}
    material = report["material_report"]
    items: list[dict[str, Any]] = []
    for f in sorted(report["findings"], key=lambda x: _SEVERITY_ORDER.get(x["severity"], 9)):
        if f["severity"] not in _KINDS:
            continue
        fid = f["id"]
        auto = mode == "auto" and fid in _AUTO_FIXABLE and not (loaded and fid in _ORIENTATION_FIXES)
        support_g = material["estimated"]["support_g"] if fid in {"SUP-001", "SUP-002"} else 0
        items.append(
            {
                "id": fid,
                "kind": _KINDS[f["severity"]],
                "issue": f["message"],
                "action": f.get("fix"),
                "saves_g": support_g or None,
                "needs_user": not auto,
            }
        )
    split = report["metrics"].get("split_suggestion")
    if split:
        items.append(_split_item(split, material["estimated"]["density_g_cm3"], loaded))
    hollow = report["metrics"].get("hollow_suggestion")
    if hollow:
        items.append(_hollow_item(hollow, loaded))
    walls = material.get("wall_saving")
    if walls:
        shell = f"{walls['shell_mm']:g} mm of solid shell"
        if walls["shell_mm"] < walls["min_wall_mm"]:
            shell += f", less than the {walls['min_wall_mm']:g} mm wall minimum, so infill has to carry more"
        items.append(
            {
                "id": "SAVE-WALLS",
                "kind": "saving",
                "issue": f"Uses {walls['from_perimeters']} walls; the use-case minimum is {walls['to_perimeters']} ({shell}).",
                "action": "Set brief.efficiency_priority=material to print at the minimum. Less durable; test loaded parts.",
                "saves_g": walls["saves_g"],
                "needs_user": True,
            }
        )
    return items


def _change_line(label: str, change: dict[str, Any], sliced_now: bool) -> str:
    if not change["basis"]:
        return f"{label}: material not comparable (no valid measurement in both runs)"
    saved = change["saved_g"]
    pct = f" ({abs(change['saved_pct']):g}%)" if change.get("saved_pct") is not None else ""
    if saved > 0:
        text = f"saved {saved:g} g{pct}"
    elif saved < 0:
        text = f"uses {-saved:g} g more{pct}"
    else:
        text = "no material change"
    basis = change["basis"]
    if basis == "estimated" and sliced_now:
        basis = "both estimated, because the earlier run was not sliced; not comparable with the sliced total above"
    minutes = change.get("saved_min")
    if minutes:
        text += f", {abs(minutes):g} min {'faster' if minutes > 0 else 'slower'}"
    return f"{label}: {text} · {change['from_g']:g} → {change['to_g']:g} g per copy [{basis}]"


def render_summary(report: dict[str, Any], *, verbose: bool = False) -> str:
    material = report["material_report"]
    estimated = material["estimated"]
    sliced = material.get("sliced")
    last = report["changes"]["since_last"]
    first = report["changes"]["since_first"]

    verdict = f"Verdict: {report['verdict']}"
    if last and last["verdict_before"] != report["verdict"]:
        verdict += f" (was {last['verdict_before']})"
    lines = [verdict, f"File: {report['file']} · {report['material']} · {report['brief']['use_case']}"]
    if sliced and sliced.get("job_total_g") is not None:
        lines.append(
            f"Material: {sliced['job_total_g']} g, {sliced.get('job_time_min')} min for the whole job [sliced] "
            f"({sliced['quantity']} × {sliced['per_copy_g']} g, coupon {sliced['coupon_g']} g)"
        )
    else:
        lines.append(
            f"Material: ~{estimated['total_g']} g, ~{estimated['time_min']} min for the whole job [estimated] "
            f"(per copy: part {estimated['part_g']} g, supports {estimated['support_g']} g; coupon {estimated['coupon_g']} g)"
        )

    if sliced and sliced.get("supports_enabled"):
        lines.append(f"Supports: approved and in the print file, about {estimated['support_g']} g per copy [estimated]; they are removed by hand and leave marks")

    if report["metrics"].get("unitless_format") and not report["brief"].get("size_mm"):
        size = " × ".join(f"{v:g}" for v in report["metrics"]["extents_mm"])
        lines.append(f"Size: {size} mm, assuming the file is in millimetres (this format has no units)")

    gap = report["metrics"].get("smallest_gap_mm")
    if gap is not None:
        lines.append(f"Smallest gap between the {report['metrics']['body_count']} separate bodies: {gap:g} mm, measured in the model")

    sliced_now = bool(sliced and sliced.get("job_total_g") is not None)
    if last:
        lines += ["", _change_line("Since last run", last, sliced_now)]
        if first:
            lines.append(_change_line("Since first run", first, sliced_now))
        for fid, message in last["resolved"].items():
            lines.append(f"  no longer reported: {fid} {message}")
        for fid, message in last["new_issues"].items():
            lines.append(f"  new: {fid} {message}")
        if last["settings_changed"]:
            changed = ", ".join(f"{k} {a} → {b}" for k, (a, b) in last["settings_changed"].items())
            lines.append(f"  settings also changed: {changed}")

    for f in report["findings"]:
        if f["severity"] == "gate":
            lines += ["", f"SAFETY GATE (not a certification): {f['message']}"]

    lines.append("")
    if report["improvements"]:
        lines.append(f"Can be improved (mode: {report['improvement_mode']}):")
        for i, item in enumerate(report["improvements"], 1):
            tags = [item["kind"].replace("_", " ")]
            if item["saves_g"]:
                tags.append(f"saves up to ~{item['saves_g']:g} g per copy")
            tags.append("ask user" if item["needs_user"] else "auto")
            lines.append(f"  {i}. [{' · '.join(tags)}] {item['id']}: {item['issue']}")
            if item["action"]:
                lines.append(f"     → {item['action']}")
    else:
        lines.append("Can be improved: nothing found at the current use-case settings.")

    if verbose:
        lines += [f"  note {f['id']}: {f['message']}" for f in report["findings"] if f["severity"] == "info"]
    if report.get("assembly"):
        from .fits import render_assembly

        lines += render_assembly(report["assembly"], with_findings=False).splitlines()
    notes = [x for x in report.get("learned") or [] if x["severity"] == "info"]
    lines += [f"Learned from earlier prints: {x['message']}" for x in notes]
    if report.get("learned_error"):
        lines.append(f"Earlier prints were not used: {report['learned_error']}")
    declared = [c.get("name") or "unnamed" for c in report["brief"].get("clearances") or [] if c.get("measured_mm") is None and c.get("model_mm") is None]
    if declared:
        lines.append(f"Fits use the gap declared in the brief, not one measured in the model: {', '.join(declared)}")
    attempt = report.get("slice_attempt") or {}
    if not attempt.get("available", True):
        lines.append(f"Not sliced: {attempt.get('error')}")
    if report["coupon"].get("recommended"):
        lines.append("Test coupon: " + "; ".join(report["coupon"].get("reasons", [])[:2]))
    if report.get("slice"):
        artifact = report["slice"].get("artifact_3mf") or report["slice"].get("artifact_gcode")
        if artifact:
            lines.append(f"Print file: {artifact}")
    if report.get("renders"):
        lines.append(f"Pictures of the changes: {report['renders']['jpg']} (also .svg)")
    elif report.get("renders_error"):
        lines.append(f"Pictures could not be drawn: {report['renders_error']}")
    if report.get("preview"):
        lines.append(f"Preview: {report['preview']}")
    lines.append(f"Details: {report['report_path']}")
    return "\n".join(lines)


def combine_pieces(reports: list[dict[str, Any]], limits: dict[str, Any]) -> dict[str, Any]:
    """Whole-job totals and budget check for a part printed as several pieces."""
    sliced = [r["material_report"].get("sliced") or {} for r in reports]
    is_sliced = all(s.get("job_total_g") is not None for s in sliced)
    if is_sliced:
        grams = sum(s["job_total_g"] for s in sliced)
        times = [s.get("job_time_min") for s in sliced]
    else:
        estimates = [r["material_report"]["estimated"] for r in reports]
        grams = sum(e["total_g"] for e in estimates)
        times = [e["time_min"] for e in estimates]
    minutes = None if None in times else sum(times)
    costs = [
        (s["job_total_g"] if is_sliced else r["material_report"]["estimated"]["total_g"]) * price
        for r, s in zip(reports, sliced)
        if (price := r["material_report"]["budget"]["material_cost_per_g"]) is not None
    ]
    cost = sum(costs) if len(costs) == len(reports) else None

    problems = []
    for field, value, unit in (
        ("max_material_g", grams, " g"),
        ("max_time_min", minutes, " min"),
        ("max_cost", cost, ""),
    ):
        limit = limits.get(field)
        if limit is None:
            continue
        if value is None:
            problems.append({"field": field, "severity": "warning", "message": f"{field} of {limit:g}{unit} could not be checked."})
        elif value > limit:
            problems.append(
                {
                    "field": field,
                    "severity": "error" if is_sliced else "warning",
                    "message": f"Over budget: {value:.2f}{unit} for all pieces, limit {limit:g}{unit}.",
                }
            )
    verdicts = [r["verdict"] for r in reports]
    if any(p["severity"] == "error" for p in problems):
        verdicts.append("FAIL")
    elif problems:
        verdicts.append("CAUTION — TEST FIRST")
    ranks = ("FAIL", "NEEDS SUPPORTS", "CAUTION", "PASS", "READY")
    return {
        "verdict": min(verdicts, key=lambda v: next(i for i, rank in enumerate(ranks) if v.startswith(rank))),
        "basis": "sliced" if is_sliced else "estimated",
        "total_g": round(grams, 2),
        "time_min": None if minutes is None else round(minutes, 1),
        "cost": None if cost is None else round(cost, 2),
        "limits": limits,
        "problems": problems,
    }


def render_combined(combined: dict[str, Any]) -> str:
    minutes = "unknown time" if combined["time_min"] is None else f"{combined['time_min']:g} min"
    lines = [
        f"All pieces together: {combined['verdict']}",
        f"Material: {combined['total_g']:g} g, {minutes} [{combined['basis']}]",
    ]
    if combined.get("print_file"):
        lines.append(f"One print file with all pieces: {combined['print_file']}")
    return "\n".join(lines + [f"  {p['message']}" for p in combined["problems"]])
