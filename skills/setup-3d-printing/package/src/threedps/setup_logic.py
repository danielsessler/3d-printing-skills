"""Setup detection/configuration and environment doctor for setup-3d-printing."""

from __future__ import annotations

import importlib.metadata
import math
import shutil
import sys
from pathlib import Path
from typing import Any

from . import __version__
from . import paths as pths
from .brief import normalize_material
from .data import materials
from .slicers import (
    DEFAULT_BED_TYPE,
    ProfileIndex,
    SlicerError,
    detect_slicers,
    list_available_presets,
    normalize_backend,
    pick_presets,
    select_filament,
    validate_json_presets,
)


def _positive(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise SlicerError(f"{name} must be a positive number")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise SlicerError(f"{name} must be a positive number") from exc
    if not math.isfinite(number) or number <= 0:
        raise SlicerError(f"{name} must be a positive finite number")
    return number


def _parse_bed_from_machine(machine: dict[str, Any]) -> list[float] | None:
    area = machine.get("printable_area")
    height = machine.get("printable_height")
    try:
        h = float(height) if height is not None else 250.0
        if not math.isfinite(h) or h <= 0:
            h = 250.0
    except (TypeError, ValueError):
        h = 250.0
    points: list[tuple[float, float]] = []
    if isinstance(area, list):
        for point in area:
            try:
                x, y = str(point).split("x")
                px, py = float(x), float(y)
                if math.isfinite(px) and math.isfinite(py):
                    points.append((px, py))
            except Exception:
                continue
    elif isinstance(area, str) and area:
        for token in area.split(","):
            if "x" in token:
                try:
                    x, y = token.split("x")
                    px, py = float(x), float(y)
                    if math.isfinite(px) and math.isfinite(py):
                        points.append((px, py))
                except Exception:
                    continue
    if not points:
        return None
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    width = max(xs) - min(xs)
    depth = max(ys) - min(ys)
    if width <= 0 or depth <= 0:
        return None
    return [round(width, 1), round(depth, 1), round(h, 1)]


def detect_environment() -> dict[str, Any]:
    detected = detect_slicers()
    cfg = pths.load_config()
    configured = cfg.get("slicer", {}).get("backend")
    preferred = detected[0]["backend"] if detected else None
    return {
        "platform": sys.platform,
        "python": sys.executable,
        "venv": str(pths.venv_dir()),
        "config_dir": str(pths.config_dir()),
        "config_path": str(pths.config_path()),
        "config_exists": pths.config_path().exists(),
        "slicers": detected,
        "configured_slicer": configured,
        "configured_printer": cfg.get("printer", {}),
        "detected_preference": preferred,
        "backend_selection": "config" if configured else ("auto-detected" if preferred else None),
        "suggested_default": ("orcaslicer" if not detected else preferred),
    }


def configure(
    *,
    backend: str | None = None,
    printer_name: str | None = None,
    nozzle_mm: float = 0.4,
    layer_height_mm: float = 0.2,
    material: str | None = None,
    machine_preset: str | None = None,
    process_preset: str | None = None,
    filament_preset: str | None = None,
    bed_type: str | None = None,
    save: bool = True,
) -> dict[str, Any]:
    """Detect installed slicers, select validated real presets, derive bed size, save config."""
    nozzle = _positive(nozzle_mm, "nozzle")
    layer = _positive(layer_height_mm, "layer height")
    if layer > nozzle:
        raise SlicerError("layer height cannot exceed nozzle size")
    cfg = pths.load_config()
    detected = detect_slicers()
    if not detected:
        raise SlicerError(
            "No supported slicer found (Bambu Studio, OrcaSlicer, PrusaSlicer). "
            "Install one with the user's confirmation, or pass explicit presets later."
        )
    backend_norm = (
        normalize_backend(backend) if backend else (cfg.get("slicer", {}).get("backend") or detected[0]["backend"])
    )
    if backend_norm == "auto":
        backend_norm = detected[0]["backend"]
    info = next((d for d in detected if d["backend"] == backend_norm), None)
    if info is None:
        raise SlicerError(
            f"{backend_norm} is not installed. Detected: {', '.join(d['backend'] for d in detected)}."
        )
    try:
        material_key = normalize_material(material or "pla") or "pla"
    except ValueError as exc:
        raise SlicerError(str(exc)) from exc
    if material_key not in materials():
        raise SlicerError(f"Unknown material {material!r}; known: {', '.join(materials())}")
    if not printer_name and not machine_preset:
        printer_name = cfg.get("printer", {}).get("name")
    roots = info.get("profile_roots") or []
    extra: dict[str, Any] = {}
    if backend_norm == "prusaslicer":
        missing = [
            name
            for name, val in (
                ("--machine-preset", machine_preset),
                ("--process-preset", process_preset),
                ("--filament-preset", filament_preset),
            )
            if not val
        ]
        if missing:
            raise SlicerError(
                "PrusaSlicer needs explicit absolute .ini paths for "
                + ", ".join(missing)
                + " (auto-discovery of PrusaSlicer presets is limited in v1)."
            )
        for key, val in (
            ("machine", machine_preset),
            ("process", process_preset),
            ("filament", filament_preset),
        ):
            p = Path(str(val)).expanduser()
            if not p.is_absolute() or not p.is_file():
                raise SlicerError(f"PrusaSlicer {key} preset must be an existing absolute .ini file: {val!r}")
        presets = {
            "machine": str(Path(str(machine_preset)).expanduser()),
            "process": str(Path(str(process_preset)).expanduser()),
            "filament": str(Path(str(filament_preset)).expanduser()),
        }
        printer_model = printer_name or cfg.get("printer", {}).get("name") or Path(presets["machine"]).stem
        bed = None
        filaments_map: dict[str, str] = {}
        note = "PrusaSlicer presets pinned as .ini paths; material compatibility is checked again when slicing."
        extra = {"note": note}
    else:
        index = ProfileIndex(roots)
        presets = pick_presets(
            backend_norm,
            roots,
            material_key=material_key,
            printer_name=printer_name,
            nozzle_mm=nozzle,
            layer_height_mm=layer,
            machine=machine_preset,
            process=process_preset,
            filament=filament_preset,
        )
        # Explicit presets may bypass selection; always validate the final triple.
        problems = validate_json_presets(
            index,
            presets,
            material_key=material_key,
            printer_name=printer_name,
            nozzle_mm=nozzle,
        )
        if problems:
            raise SlicerError("Preset compatibility problems: " + "; ".join(problems))
        machine = index.resolve(presets["machine"])
        bed = _parse_bed_from_machine(machine)
        printer_model = str(machine.get("printer_model") or machine.get("name") or presets["machine"])
        printer_model = printer_model.replace("Bambu Lab ", "").replace("Bambu ", "").strip()
        if printer_model.lower().endswith(f" {nozzle:g} nozzle"):
            printer_model = printer_model[: -len(f" {nozzle:g} nozzle")].strip()
        if printer_name:
            printer_model = printer_name
        filaments_map = {}
        for mat_key in materials():
            try:
                filaments_map[mat_key] = select_filament(index, mat_key, presets["machine"])
            except SlicerError:
                continue
    previous_bed_type = cfg.get("slicer", {}).get("bed_type")
    cfg["slicer"] = {
        "backend": backend_norm,
        "path": info["path"],
        "version": info.get("version"),
        "profile_roots": roots,
        "presets": presets,
        "filaments": filaments_map,
        "command_prefix": list(info.get("command_prefix") or []),
    }
    if backend_norm in {"bambu-studio", "orcaslicer"}:
        chosen_bed = bed_type or previous_bed_type or DEFAULT_BED_TYPE
        cfg["slicer"]["bed_type"] = str(chosen_bed)
    cfg.setdefault("printer", {})
    if printer_model and cfg["printer"].get("name") not in {None, printer_model}:
        cfg["printer"]["enclosed"] = None
    cfg["printer"]["name"] = printer_model or cfg["printer"].get("name")
    if bed:
        cfg["printer"]["bed_mm"] = bed
    elif not cfg["printer"].get("bed_mm"):
        cfg["printer"]["bed_mm"] = [220.0, 220.0, 250.0]
    cfg["printer"]["nozzle_mm"] = nozzle
    cfg["printer"]["calibrated"] = bool(cfg["printer"].get("calibrated", False))
    cfg.setdefault("defaults", {})["layer_height_mm"] = layer
    cfg["defaults"]["material"] = material_key
    cfg["materials_available"] = sorted(filaments_map)
    result = {
        "saved": False,
        "config_path": str(pths.config_path()),
        "backend": backend_norm,
        "path": info["path"],
        "launch": info.get("launch", info["path"]),
        "version": info.get("version"),
        "presets": presets,
        "filaments": filaments_map,
        "printer": cfg["printer"],
        "material": material_key,
        "profile_roots": roots,
        **extra,
    }
    if backend_norm in {"bambu-studio", "orcaslicer"}:
        result["bed_type"] = cfg["slicer"].get("bed_type")
    if save:
        pths.save_config(cfg)
        result["saved"] = True
    return result


def preferences(*, improvements: str | None = None, enclosed: bool | None = None) -> dict[str, Any]:
    """Show, and optionally save, choices only the user can make. Works without a slicer."""
    cfg = pths.load_config()
    if improvements is not None:
        cfg["defaults"]["improvement_mode"] = improvements
    if enclosed is not None:
        cfg["printer"]["enclosed"] = enclosed
    if improvements is not None or enclosed is not None:
        pths.save_config(cfg)
    return {"improvement_mode": pths.improvement_mode(cfg), "enclosed": cfg["printer"]["enclosed"], "config_path": str(pths.config_path())}


def _version_tuple(text: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in text.split("."))
    except ValueError:
        raise SlicerError(f"Version must look like 1.2.3, got {text!r}") from None


def doctor(require: str | None = None) -> dict[str, Any]:
    """Report environment health: shared venv, dependencies, config, slicers.

    require: engine version the calling skill was written for.
    """
    checks: list[dict[str, Any]] = []
    if require is not None:
        checks.append(
            {
                "name": "engine_version",
                "ok": _version_tuple(__version__) >= _version_tuple(require),
                "detail": f"{__version__} (skills need {require} or newer)",
                "fix": "Re-run setup-3d-printing/scripts/setup.py to update the engine.",
            }
        )
    venv = pths.venv_dir()
    checks.append(
        {
            "name": "shared_venv",
            "ok": venv.exists(),
            "detail": str(venv) if Path(sys.prefix).resolve() == venv.resolve() else f"{venv} (this engine runs from {sys.prefix})",
            "fix": "Run setup-3d-printing/scripts/setup.py to create the shared environment.",
        }
    )
    py = pths.venv_python()
    checks.append({"name": "venv_python", "ok": py.exists(), "detail": str(py)})
    deps = {}
    for dist in ("build123d", "trimesh", "manifold3d", "numpy", "scipy", "rtree", "lxml", "opencv-python-headless", "printlint", "3dps"):
        try:
            deps[dist] = importlib.metadata.version(dist)
        except Exception:
            try:
                deps[dist] = importlib.metadata.version(dist.replace("_", "-"))
            except Exception:
                deps[dist] = None
    missing = [d for d, v in deps.items() if not v]
    checks.append(
        {
            "name": "python_deps",
            "ok": not missing,
            "detail": deps,
            "fix": "Re-run setup.py or pip install the bundled package into the shared venv.",
        }
    )
    printlint_bin = shutil.which("printlint") or str(Path(sys.executable).parent / "printlint")
    checks.append(
        {
            "name": "printlint",
            "ok": Path(printlint_bin).exists(),
            "detail": str(printlint_bin),
        }
    )
    detected = detect_slicers()
    checks.append(
        {
            "name": "slicer_installed",
            "ok": bool(detected),
            "detail": [{"backend": d["backend"], "path": d["path"], "version": d.get("version")} for d in detected],
            "fix": "Optional for static checks; install a slicer (Bambu Studio, OrcaSlicer or PrusaSlicer) with the user's confirmation to enable READY (sliced).",
        }
    )
    problem = pths.config_problem()
    checks.append(
        {
            "name": "config_readable",
            "ok": problem is None,
            "detail": problem or str(pths.config_path()),
            "fix": "Fix or delete the file. Running `3dps setup configure` keeps a backup and writes a new one.",
        }
    )
    cfg = pths.load_config()
    configured = bool(cfg.get("slicer", {}).get("backend"))
    checks.append(
        {
            "name": "workshop_configured",
            "ok": configured,
            "detail": {
                "backend": cfg.get("slicer", {}).get("backend"),
                "presets": cfg.get("slicer", {}).get("presets"),
                "printer": cfg.get("printer"),
            },
            "fix": "Run `3dps setup configure --printer '<model>' --material pla` and confirm the selected presets with the user.",
        }
    )
    mode = pths.improvement_mode(cfg)
    checks.append(
        {
            "name": "improvement_mode",
            "ok": mode is not None,
            "detail": mode or "not chosen yet (treated as ask)",
            "fix": "Ask the user, then run `3dps setup preferences --improvements ask|auto`.",
        }
    )
    by_name = {c["name"]: c for c in checks}
    engine_ok = all(
        by_name[n]["ok"] for n in ("engine_version", "shared_venv", "venv_python", "python_deps", "printlint") if n in by_name
    )
    sliced_ready = bool(by_name["slicer_installed"]["ok"] and by_name["workshop_configured"]["ok"])
    return {
        # `ok` means the static verification engine is usable; a slicer is optional.
        "ok": engine_ok,
        "sliced_ready": sliced_ready,
        "fully_configured": bool(engine_ok and sliced_ready),
        "checks": checks,
        "detected_slicers": detected,
        "config_path": str(pths.config_path()),
        "venv": str(venv),
    }


def preset_listing(backend: str, kind: str | None = None, match: str | None = None) -> dict[str, Any]:
    data = list_available_presets(backend)
    result: dict[str, Any] = {"backend": data["backend"]}
    if data["backend"] == "prusaslicer":
        result["ini_files"] = data.get("ini_files", [])
        return result
    keymap = {"machine": "machines", "process": "processes", "filament": "filaments"}
    kinds = [kind] if kind else ["machine", "process", "filament"]
    for k in kinds:
        if k not in keymap:
            raise SlicerError("kind must be machine, process or filament")
        names = data.get(keymap[k], [])
        if match:
            needle = match.lower()
            names = [n for n in names if needle in n.lower()]
        result[k] = names
    return result
