"""Thin wrapper around printlint (MIT, pinned v0.7.0) for cross-check evidence."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

PRINTLINT_PRINTERS = {"p2s", "p1s", "x1c", "a1", "a1mini", "mk4", "ender3", "voron24_350", "generic"}
PRINTLINT_MATERIALS = {"pla", "pla_silk", "petg", "asa", "abs", "tpu"}


def _printlint_bin() -> str | None:
    exe = shutil.which("printlint")
    if exe:
        return exe
    candidate = Path(sys.executable).parent / "printlint"
    if candidate.exists():
        return str(candidate)
    return None


def _printer_key(printer: str | None) -> str:
    if not printer:
        return "generic"
    low = printer.lower().replace(" ", "").replace("_", "").replace("-", "")
    aliases = {
        "ender3": "ender3",
        "voron24": "voron24_350",
        "voron2.4": "voron24_350",
        "mk4": "mk4",
        "prusamk4": "mk4",
    }
    for alias, key in aliases.items():
        if alias in low:
            return key
    for key in sorted(PRINTLINT_PRINTERS, key=len, reverse=True):
        if key != "generic" and key.replace("_", "") in low:
            if key == "a1" and "a1mini" in low:
                continue
            return key
    return "generic"


def _material_key(material: str | None) -> tuple[str, str | None]:
    key = (material or "pla").lower()
    if key in PRINTLINT_MATERIALS:
        return key, None
    # Closest printlint profile for materials it doesn't model.
    fallback = {"pa": "petg", "pc": "abs"}.get(key, "pla")
    return fallback, f"printlint has no {key!r} profile; used {fallback!r}"


def run_printlint(
    path: str | Path,
    *,
    printer: str | None = None,
    material: str | None = None,
    nozzle_mm: float = 0.4,
    layer_height_mm: float = 0.2,
    bed_mm: list[float] | None = None,
    supports: bool = False,
) -> dict[str, Any]:
    exe = _printlint_bin()
    if not exe:
        return {"available": False, "error": "printlint executable not found in the shared environment"}
    target = Path(path)
    if not target.exists():
        return {"available": True, "error": f"printlint target not found: {target}", "warnings": []}
    printer_key = _printer_key(printer)
    material_key, material_note = _material_key(material)
    cmd = [
        exe,
        "check",
        str(target),
        "--json",
        "--printer",
        printer_key,
        "--material",
        material_key,
        "--nozzle",
        str(nozzle_mm),
        "--layer-height",
        str(layer_height_mm),
        "--no-feedback-hint",
    ]
    if bed_mm and len(bed_mm) == 3:
        cmd += ["--bed", f"{bed_mm[0]:g}x{bed_mm[1]:g}x{bed_mm[2]:g}"]
    if supports:
        cmd.append("--supports")
    env = dict(os.environ)
    env["PRINTLINT_NO_FEEDBACK_HINT"] = "1"
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, env=env)
    except Exception as exc:
        return {"available": True, "error": f"could not run printlint: {exc}"}
    stdout = proc.stdout.strip()
    try:
        raw = json.loads(stdout) if stdout else {}
    except json.JSONDecodeError:
        return {
            "available": True,
            "error": f"printlint returned non-JSON (exit {proc.returncode})",
            "stderr": proc.stderr.strip()[:800],
        }
    if not raw:
        return {
            "available": True,
            "error": f"printlint returned no report (exit {proc.returncode})",
            "stderr": proc.stderr.strip()[:800],
        }
    failed = []
    for f in raw.get("findings", []):
        if f.get("ok", True):
            continue
        failed.append(
            {
                "rule": f.get("rule"),
                "severity": f.get("severity"),
                "tier": f.get("tier"),
                "message": f.get("message"),
                "fix": f.get("fix") or f.get("hint"),
                "location": f.get("location"),
                "value": f.get("value"),
                "limit": f.get("limit"),
            }
        )
    metrics = raw.get("metrics", {})
    profile = metrics.get("profile", {})
    parts = metrics.get("parts", [])
    first = parts[0] if parts else {}
    return {
        "available": True,
        "passed": bool(raw.get("passed")),
        "score": raw.get("score"),
        "warnings": raw.get("warnings", 0),
        "exit_code": proc.returncode,
        "printer_profile": printer_key,
        "material_profile": material_key,
        "material_note": material_note,
        "est_total_mass_g": metrics.get("est_total_mass_g"),
        "mass_source": metrics.get("mass_source"),
        "profile": {
            "bed_mm": profile.get("bed_mm"),
            "max_overhang_deg": profile.get("max_overhang_deg"),
            "min_wall_mm": profile.get("min_wall_mm"),
            "min_clearance_mm": profile.get("min_clearance_mm"),
            "wall_loops": profile.get("wall_loops"),
            "infill": profile.get("infill"),
        },
        "mesh": {
            "watertight": first.get("watertight"),
            "manifold": first.get("manifold"),
            "bed_contact_mm2": first.get("bed_contact_mm2"),
            "bed_contact_ratio": first.get("bed_contact_ratio"),
            "est_mass_g": first.get("est_mass_g"),
            "triangles": first.get("triangles"),
        },
        "failed_findings": failed,
    }
