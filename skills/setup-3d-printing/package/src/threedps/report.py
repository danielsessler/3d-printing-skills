"""Human-readable Markdown rendering of verification reports."""

from __future__ import annotations

from typing import Any


def _fmt(value: Any, digits: int = 2) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def render_markdown(report: dict[str, Any]) -> str:
    verdict = report.get("verdict")
    brief = report.get("brief") or {}
    metrics = report.get("metrics") or {}
    mat = report.get("material_report") or {}
    est = mat.get("estimated") or {}
    lines: list[str] = []
    name = brief.get("name") or report.get("file") or "part"
    lines.append(f"# Print verification — {name}")
    lines.append("")
    lines.append(f"**Verdict: `{verdict}`**")
    lines.append("")
    counts = report.get("counts") or {}
    lines.append(
        f"- File: `{report.get('file')}`"
    )
    lines.append(
        f"- Use case: `{brief.get('use_case')}` · Material: `{report.get('material')}`"
        + (" (auto-selected)" if report.get("material_auto_selected") else "")
        + f" · Environment: `{brief.get('environment')}` · Load: `{brief.get('load')}`"
    )
    lines.append(
        f"- Printer/bed: `{brief.get('printer') or 'unspecified'}` / {metrics.get('bed_mm')} mm · nozzle {brief.get('nozzle_mm')} mm · layer {brief.get('layer_height_mm')} mm"
    )
    lines.append(
        f"- Findings: {counts.get('errors', 0)} error(s), {counts.get('warnings', 0)} warning(s), {counts.get('gates', 0)} safety gate(s), {counts.get('info', 0)} note(s)"
    )
    if report.get("safety_gate"):
        lines.append("- **Safety gate active: this report is not a safety certification.**")
    lines.append("")

    # Findings
    lines.append("## Findings")
    lines.append("")
    findings = report.get("findings") or []
    if not findings:
        lines.append("No findings.")
    else:
        order = {"error": 0, "gate": 1, "warning": 2, "info": 3}
        for f in sorted(findings, key=lambda x: order.get(x.get("severity"), 9)):
            loc = ""
            if f.get("location"):
                loc = f" — location: `{f['location']}`"
            lines.append(f"- **{str(f.get('severity')).upper()}** `{f.get('id')}` ({f.get('category')}): {f.get('message')}{loc}")
            if f.get("fix"):
                lines.append(f"  - Fix: {f['fix']}")
    lines.append("")

    # Measurements
    lines.append("## Measured facts")
    lines.append("")
    over = metrics.get("overhang") or {}
    thin = metrics.get("thin_walls") or {}
    lines.append(f"- Extents: {metrics.get('extents_mm')} mm · volume {metrics.get('volume_mm3')} mm³ · surface {metrics.get('surface_area_mm2')} mm²")
    lines.append(
        f"- Watertight: {_fmt(metrics.get('watertight'))} · winding consistent: {_fmt(metrics.get('winding_consistent'))} · bodies: {metrics.get('body_count')} · floating: {metrics.get('floating_components')}"
    )
    lines.append(
        f"- Bed: fits current={_fmt(metrics.get('fits_bed_current'))} · seated Z0={_fmt(metrics.get('seated_at_z0'))} · contact area {metrics.get('bed_contact_area_mm2')} mm²"
    )
    lines.append(
        f"- Overhang beyond {over.get('limit_deg')}°: {over.get('area_mm2')} mm² (projected {over.get('projected_area_mm2')} mm², worst {over.get('worst_angle_deg')}°) · bridge/ceiling area {over.get('bridge_area_mm2')} mm²"
    )
    lines.append(
        f"- Thin walls below {thin.get('threshold_mm')} mm: min {thin.get('min_mm')} mm · p5 {thin.get('p5_mm')} mm · {thin.get('thin_fraction', 0) * 100:.1f}% of {thin.get('samples', 0)} sampled walls"
    )
    candidates = metrics.get("orientation_candidates") or []
    if candidates:
        lines.append("- Orientation candidates (heuristic):")
        for c in candidates[:3]:
            lines.append(
                f"  - rotate xyz {c.get('euler_xyz_deg')}° → overhang {c.get('overhang_area_mm2')} mm², contact {c.get('bed_contact_area_mm2')} mm², height {c.get('height_mm')} mm, fits={_fmt(c.get('fits_bed'))}"
            )
    lines.append("")

    # Material
    lines.append("## Material use")
    lines.append("")
    lines.append(
        f"- Estimated ({est.get('method')}): **{est.get('total_g')} g** total · part {est.get('part_g')} g · supports {est.get('support_g')} g · purge {est.get('purge_g')} g · coupon {est.get('coupon_g')} g · time ~{est.get('time_min')} min"
    )
    settings = est.get("settings_used") or {}
    lines.append(
        f"- Assumed settings: {settings.get('perimeters')} perimeters, {settings.get('infill_pct')}% infill, {settings.get('quantity')}× quantity"
    )
    if mat.get("sliced"):
        sl = mat["sliced"]
        lines.append(
            f"- Sliced (measured, per copy): **{sl.get('total_g')} g** · {sl.get('time_min')} min · supports enabled={_fmt(sl.get('supports_enabled'))}"
        )
        lines.append(
            f"- Sliced job total: **{sl.get('job_total_g')} g** · {sl.get('job_time_min')} min (quantity {sl.get('quantity')}, coupon {sl.get('coupon_g')} g)"
        )
    coupon_info = mat.get("coupon") or {}
    if coupon_info.get("requested"):
        lines.append(
            f"- Coupon: requested · source={coupon_info.get('source')} · {coupon_info.get('grams')} g · {coupon_info.get('time_min')} min"
        )
    budget = mat.get("budget") or {}
    if any(budget.get(k) is not None for k in ("max_material_g", "max_time_min", "max_cost", "material_cost_per_g")):
        lines.append(
            f"- Budget: material ≤ {budget.get('max_material_g')} g · time ≤ {budget.get('max_time_min')} min · cost ≤ {budget.get('max_cost')} · price/g={budget.get('material_cost_per_g')}"
        )
    tips = mat.get("savings_tips") or []
    if tips:
        lines.append("- Material-saving notes:")
        for t in tips:
            lines.append(f"  - {t}")
    lines.append("")

    # Slice / lint
    if report.get("slice_attempt") and not report["slice_attempt"].get("available", True):
        lines.append(f"> Slice skipped: {report['slice_attempt'].get('error')}")
        lines.append("")
    if report.get("slice"):
        sl = report["slice"]
        lines.append("## Slice result")
        lines.append("")
        source = f" (source: {sl.get('backend_source')})" if sl.get("backend_source") else ""
        lines.append(
            f"- Backend: `{sl.get('backend')}`{source} · failed={_fmt(sl.get('failed'))} · warnings={len(sl.get('warnings') or [])}"
        )
        if sl.get("error"):
            lines.append(f"- Error: {sl.get('error')}")
        if sl.get("artifact_3mf"):
            lines.append(f"- 3MF: `{sl.get('artifact_3mf')}`")
        if sl.get("artifact_gcode"):
            lines.append(f"- G-code: `{sl.get('artifact_gcode')}`")
        if sl.get("profiles_used"):
            lines.append(f"- Presets used: `{sl.get('profiles_used')}`")
        if sl.get("bed_type"):
            lines.append(f"- Bed type: `{sl.get('bed_type')}`")
        if sl.get("effective_settings"):
            lines.append(f"- Effective slicer settings (from G-code): `{sl.get('effective_settings')}`")
        if sl.get("requested_settings"):
            lines.append(f"- Requested settings: `{sl.get('requested_settings')}`")
        if report.get("coupon", {}).get("slice"):
            cs = report["coupon"]["slice"]
            lines.append(
                f"- Coupon slice: available={_fmt(cs.get('available'))} failed={_fmt(cs.get('failed'))} grams={cs.get('total_g')} time={cs.get('time_min')} min"
            )
        lines.append("")
    lint = report.get("lint")
    if lint:
        lines.append("## printlint cross-check")
        lines.append("")
        lines.append(
            f"- passed={_fmt(lint.get('passed'))} · score={lint.get('score')} · profile={lint.get('printer_profile')}/{lint.get('material_profile')} · failed findings={lint.get('failed_count')}"
        )
        if lint.get("material_note"):
            lines.append(f"- Note: {lint.get('material_note')}")
        lines.append("")

    coupon = report.get("coupon") or {}
    if coupon.get("recommended"):
        lines.append("## Test coupon")
        lines.append("")
        for r in coupon.get("reasons") or []:
            lines.append(f"- {r}")
        lines.append("- Generate one with: `3dps coupon --out <job-dir>/coupon.stl`, then record the result with `3dps calibrate record ...`.")
        lines.append("")

    if report.get("preview"):
        lines.append(f"Preview: `{report['preview']}`")
        lines.append("")

    assumptions = brief.get("assumptions") or []
    if assumptions:
        lines.append("## Recorded assumptions")
        lines.append("")
        for a in assumptions:
            lines.append(f"- {a}")
        lines.append("")

    lines.append("---")
    lines.append("Geometry checks are heuristics; only a successful slice raises confidence to READY, and physical strength/safety always requires real testing.")
    lines.append("")
    return "\n".join(lines)
