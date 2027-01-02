"""The user's print log: what came out of the printer, and what that says about the next part.

One local file for all projects. Lessons are worked out from the records each time and never
stored, so removing a wrong record also removes what was learned from it.
"""

from __future__ import annotations

import json
import math
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .data import normalize_material_key

RESULTS = ("success", "partial", "fail")
FIT_RESULTS = ("good", "tight", "loose")
# Problem -> what it is called in a sentence.
PROBLEMS = {
    "warping": "corners lifted (warping)",
    "adhesion": "it came off the bed",
    "fell-over": "it wobbled or fell over",
    "sagging": "overhangs or bridges sagged",
    "stringing": "strings between the parts",
    "layer-split": "layers came apart while printing",
    "broke": "it broke in use",
    "fused": "moving parts were stuck together",
    "supports-stuck": "supports were hard to remove",
    "rough-surface": "rough or ugly surface",
    "elephant-foot": "the first layers were too wide",
    "softened": "it went soft or sagged in the heat",
    "other": "another problem",
}
# How much a part asks of the printer, for problems where that can be measured. Higher is harder.
_DEMAND = {
    "warping": "footprint_mm",
    "adhesion": "slenderness",
    "fell-over": "slenderness",
    "sagging": "overhang_deg",
}
_FIT_STEP_MM = 0.05


def log_path() -> Path:
    from .paths import data_dir

    return data_dir() / "prints.json"


def load_records() -> list[dict[str, Any]]:
    path = log_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        records = data["prints"]
        if not isinstance(records, list) or any(not isinstance(r, dict) or "id" not in r for r in records):
            raise ValueError("it must hold a list of prints")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"The print log {path} cannot be read: {exc}. Repair or move it; it is not overwritten") from exc
    return records


def _save(records: list[dict[str, Any]]) -> Path:
    path = log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(prefix=".prints-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"schema_version": 1, "prints": records}, indent=2, ensure_ascii=False) + "\n")
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
    return path


def conditions(brief: dict[str, Any], metrics: dict[str, Any], material: str, settings: tuple[int, float]) -> dict[str, Any]:
    """What a print depends on, in the form it is logged and compared."""
    x, y, z = (float(v) for v in metrics["extents_mm"])
    contact = float(metrics.get("bed_contact_area_mm2") or 0.0)
    return {
        "material": material,
        "printer": brief.get("printer"),
        "nozzle_mm": brief.get("nozzle_mm"),
        "layer_height_mm": brief.get("layer_height_mm"),
        "walls": settings[0],
        "infill_pct": settings[1],
        "supports": bool(brief.get("supports_allowed")),
        "use_case": brief.get("use_case"),
        "load": brief.get("load"),
        "load_direction": brief.get("load_direction"),
        "footprint_mm": round(math.hypot(x, y), 1),
        "slenderness": round(z / math.sqrt(contact), 2) if contact > 0 else None,
        "overhang_deg": (metrics.get("overhang") or {}).get("worst_angle_deg"),
    }


def _from_report(report: dict[str, Any]) -> dict[str, Any]:
    used = report["material_report"]["estimated"]["settings_used"]
    return conditions(report["brief"], report["metrics"], report["material"], (used["perimeters"], used["infill_pct"]))


def _fits(entries: list[str], report: dict[str, Any] | None) -> list[dict[str, Any]]:
    """'lid=good' looks the joint up in the report; 'sliding:0.25=tight' gives kind and gap."""
    from .brief import FIT_KINDS

    fits = []
    declared = {str(c.get("name")): c for c in ((report or {}).get("brief") or {}).get("clearances") or []}
    for entry in entries:
        what, _, outcome = entry.rpartition("=")
        outcome = outcome.strip().lower()
        if not what or outcome not in FIT_RESULTS:
            raise ValueError(f"--fit needs NAME=RESULT or KIND:GAP=RESULT with result {', '.join(FIT_RESULTS)}, got {entry!r}")
        if what in declared:
            joint = declared[what]
            kind, gap = str(joint.get("kind") or "").lower(), joint.get("model_mm", joint.get("designed_mm"))
        else:
            kind, _, number = what.partition(":")
            kind = kind.strip().lower()
            try:
                gap = float(number)
            except ValueError as exc:
                known = f" Declared fits: {', '.join(declared)}." if declared else ""
                raise ValueError(f"Unknown fit {what!r}.{known} Or write it as KIND:GAP, such as sliding:0.25") from exc
        if kind not in FIT_KINDS:
            raise ValueError(f"{what}: the fit kind must be one of {', '.join(FIT_KINDS)}")
        if gap is None or not math.isfinite(float(gap)):
            raise ValueError(f"{what}: no gap is known for this fit; write it as {kind}:GAP={outcome}")
        fits.append({"kind": kind, "gap_mm": round(float(gap), 3), "result": outcome})
    return fits


def add_record(
    *,
    result: str,
    report: dict[str, Any] | None = None,
    part: str | None = None,
    problems: list[str] | None = None,
    solved: list[str] | None = None,
    fix: str | None = None,
    fits: list[str] | None = None,
    notes: str | None = None,
    material: str | None = None,
    nozzle_mm: float | None = None,
) -> dict[str, Any]:
    """Validate and save one print. Settings come from the part's last report when there is one."""
    from .paths import load_config

    if result not in RESULTS:
        raise ValueError(f"result must be one of {', '.join(RESULTS)}, got {result!r}")
    for tag in [*(problems or []), *(solved or [])]:
        if tag not in PROBLEMS:
            raise ValueError(f"Unknown problem {tag!r}. Use one of: {', '.join(PROBLEMS)}")
    if solved and not fix:
        raise ValueError("--solved needs --fix, which says what helped")
    if set(problems or []) & set(solved or []):
        raise ValueError("A problem cannot both appear and be solved in the same print")
    if report:
        about = _from_report(report)
    else:
        config = load_config()
        about = {
            "material": normalize_material_key(config["defaults"]["material"]),
            "printer": config["printer"]["name"],
            "nozzle_mm": config["printer"]["nozzle_mm"],
        }
    if material:
        about["material"] = normalize_material_key(material)
    if nozzle_mm is not None:
        if not math.isfinite(nozzle_mm) or nozzle_mm <= 0:
            raise ValueError("nozzle must be a positive number")
        about["nozzle_mm"] = nozzle_mm
    if not about["material"]:
        raise ValueError("The material is not known; add --material")
    records = load_records()
    record = {
        "id": max((int(r["id"]) for r in records), default=0) + 1,
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "part": part or ((report or {}).get("brief") or {}).get("name"),
        "result": result,
        "problems": sorted(set(problems or [])),
        "solved": sorted(set(solved or [])),
        "fix": fix,
        "fits": _fits(fits or [], report),
        "notes": notes,
        "verdict": (report or {}).get("verdict"),
        "conditions": about,
    }
    _save([*records, record])
    return record


def remove_record(number: int) -> dict[str, Any]:
    records = load_records()
    found = next((r for r in records if r["id"] == number), None)
    if found is None:
        raise ValueError(f"There is no print {number} in the log")
    _save([r for r in records if r["id"] != number])
    return found


def _comparable(records: list[dict[str, Any]], now: dict[str, Any]) -> list[dict[str, Any]]:
    """Prints with the same material and nozzle, and not from another printer."""
    out = []
    for record in records:
        about = record.get("conditions") or {}
        printers = {about.get("printer"), now.get("printer")} - {None}
        if about.get("material") == now.get("material") and about.get("nozzle_mm") == now.get("nozzle_mm") and len(printers) < 2:
            out.append(record)
    return out


def learned_clearances(records: list[dict[str, Any]], now: dict[str, Any]) -> dict[str, float]:
    """Gap per fit kind that came out right, unless a later print contradicts it."""
    good: dict[str, float] = {}
    for record in _comparable(records, now):
        for fit in record.get("fits") or []:
            kind, gap = fit["kind"], fit["gap_mm"]
            if fit["result"] == "good":
                good[kind] = gap
            elif kind in good and (gap >= good[kind] if fit["result"] == "tight" else gap <= good[kind]):
                del good[kind]
    return good


def _fit_lessons(past: list[dict[str, Any]], good: dict[str, float], clearances: list[dict[str, Any]]) -> list[dict[str, Any]]:
    lessons = []
    for entry in clearances:
        kind, gap = str(entry.get("kind") or "").lower(), entry.get("model_mm", entry.get("designed_mm"))
        if gap is None or kind in good or entry.get("measured_mm") is not None:
            continue
        seen = [f for r in past for f in r.get("fits") or [] if f["kind"] == kind]
        tight = max((f["gap_mm"] for f in seen if f["result"] == "tight"), default=None)
        loose = min((f["gap_mm"] for f in seen if f["result"] == "loose"), default=None)
        name = entry.get("name") or kind
        if tight is not None and gap <= tight + 1e-9:
            target = tight + 2 * _FIT_STEP_MM if loose is None or loose <= tight else (tight + loose) / 2
            lessons.append(
                {"id": "LEARN-FIT", "severity": "warning", "problem": "fit", "message": f"{name}: a {kind} fit with {tight:g} mm per side was too tight in an earlier print, and this one has {gap:g} mm.", "fix": f"Try about {target:.2f} mm per side, and test that joint alone first."}
            )
        elif loose is not None and gap >= loose - 1e-9:
            target = max(loose - 2 * _FIT_STEP_MM, 0.0) if tight is None else (tight + loose) / 2
            lessons.append(
                {"id": "LEARN-FIT", "severity": "warning", "problem": "fit", "message": f"{name}: a {kind} fit with {loose:g} mm per side was too loose in an earlier print, and this one has {gap:g} mm.", "fix": f"Try about {target:.2f} mm per side, and test that joint alone first."}
            )
    return lessons


def _as_hard(problem: str, now: dict[str, Any], before: dict[str, Any], margin: float) -> bool:
    """Whether the first part asks at least as much of the printer as the second one."""
    if problem == "broke":
        weaker = now.get("walls", 0) <= before.get("walls", 99) and now.get("infill_pct", 0) <= before.get("infill_pct", 100)
        return weaker and now.get("use_case") == before.get("use_case")
    field = _DEMAND.get(problem)
    if field is None or before.get(field) is None or now.get(field) is None:
        return True
    return float(now[field]) >= float(before[field]) * margin


def lessons(records: list[dict[str, Any]], now: dict[str, Any], clearances: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """What earlier prints say about this part. Solved problems are notes, open ones warnings."""
    past = _comparable(records, now)
    out = _fit_lessons(past, learned_clearances(records, now), clearances or [])
    for problem, words in PROBLEMS.items():
        if problem == "other":
            continue
        hits = [i for i, r in enumerate(past) if problem in (r.get("problems") or [])]
        relevant = [i for i in hits if _as_hard(problem, now, past[i]["conditions"], 0.9)]
        if not relevant:
            continue
        last = relevant[-1]
        before = past[last]
        later = past[last + 1 :]
        where = f"print {before['id']}" + (f" ({before['part']})" if before.get("part") else "")
        times = f", {len(hits)} times so far" if len(hits) > 1 else ""
        helped = next((r for r in reversed(past) if problem in (r.get("solved") or []) and r.get("fix")), None)
        if helped and helped["id"] > before["id"]:
            out.append({"id": f"LEARN-{problem.upper()}", "severity": "info", "problem": problem, "message": f"Earlier with this material {words} in {where}{times}. What helped: {helped['fix']}.", "fix": f"Do the same again: {helped['fix']}."})
            continue
        if any(r["result"] == "success" and _as_hard(problem, r["conditions"], before["conditions"], 0.95) for r in later):
            continue
        tried = f" Tried so far: {helped['fix']}." if helped else ""
        out.append({"id": f"LEARN-{problem.upper()}", "severity": "warning", "problem": problem, "message": f"Earlier with this material {words} in {where}{times}, and no later print shows that it is solved.{tried}", "fix": "Change one thing that addresses the cause, print a small test, and log the result."})
    return out


def as_findings(found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {"id": x["id"], "severity": x["severity"], "category": "learned", "message": x["message"], "fix": x["fix"], "location": None, "source": "print log"}
        for x in found
    ]


def render_log(records: list[dict[str, Any]], *, material: str | None = None) -> str:
    """Overview with the success rate per material, what works, and the latest prints."""
    wanted = normalize_material_key(material)
    shown = [r for r in records if wanted is None or r["conditions"].get("material") == wanted]
    if not shown:
        return "No prints logged yet" + (f" with {wanted}." if wanted else ".") + " Add one with `3dps log add`."
    lines = []
    for key in sorted({r["conditions"]["material"] for r in shown}):
        group = [r for r in shown if r["conditions"]["material"] == key]
        good = sum(r["result"] == "success" for r in group)
        lines.append(f"{key}: {good} of {len(group)} prints went well")
        for about in {(r["conditions"].get("printer"), r["conditions"].get("nozzle_mm")): r["conditions"] for r in group}.values():
            fits = learned_clearances(group, about)
            if fits:
                text = ", ".join(f"{kind} {gap:g} mm" for kind, gap in sorted(fits.items()))
                lines.append(f"  gaps that fit ({about.get('printer') or 'any printer'}, {about.get('nozzle_mm'):g} mm nozzle): {text}")
        for fixed in [r for r in group if r.get("solved")]:
            lines.append(f"  solved {', '.join(fixed['solved'])}: {fixed['fix']} (print {fixed['id']})")
    lines.append("")
    for r in shown[-10:]:
        bits = [r["at"][:10], r.get("part") or "unnamed", r["conditions"]["material"], r["result"]]
        bits += [", ".join(r["problems"])] if r["problems"] else []
        bits += [f"{f['kind']} {f['gap_mm']:g} mm {f['result']}" for f in r["fits"]]
        bits += [r["notes"]] if r.get("notes") else []
        lines.append(f"{r['id']}. " + " · ".join(bits))
    return "\n".join(lines)
