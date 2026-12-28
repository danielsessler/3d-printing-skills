"""User-level paths and config storage.

All state lives outside the repo so the skills work from any project:

    config dir : ~/.config/3d-printing-skills   (or $THREEDPS_CONFIG_DIR)
    data dir   : ~/.local/share/3d-printing-skills (or $THREEDPS_DATA_DIR)
    venv       : <data dir>/venv                (or $THREEDPS_VENV)
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

APP_NAME = "3d-printing-skills"
OUTPUT_DIR_NAME = "3dps-output"
IMPROVEMENT_MODES = ("ask", "auto")


def _env_path(name: str, default: Path) -> Path:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return Path(raw).expanduser()


def config_dir() -> Path:
    return _env_path("THREEDPS_CONFIG_DIR", Path.home() / ".config" / APP_NAME)


def data_dir() -> Path:
    return _env_path("THREEDPS_DATA_DIR", Path.home() / ".local" / "share" / APP_NAME)


def venv_dir() -> Path:
    return _env_path("THREEDPS_VENV", data_dir() / "venv")


def venv_python() -> Path:
    """Path to the python interpreter inside the shared venv."""
    v = venv_dir()
    posix = v / "bin" / "python"
    if posix.exists():
        return posix
    windows = v / "Scripts" / "python.exe"
    if windows.exists():
        return windows
    return posix


def config_path() -> Path:
    return config_dir() / "config.json"


def default_output_dir(model: Path) -> Path:
    """Per-model output folder inside the shared, git-ignored 3dps-output/ folder."""
    parent = model.parent
    root = parent if parent.name == OUTPUT_DIR_NAME else parent / OUTPUT_DIR_NAME
    # Other formats keep their suffix so that part.stl and part.step do not share results.
    return root / (model.stem if model.suffix.lower() == ".stl" else f"{model.stem}{model.suffix.lower()}")


def prepare_output_dir(path: Path) -> Path:
    """Create an output folder; a surrounding 3dps-output/ gets a .gitignore covering itself."""
    path.mkdir(parents=True, exist_ok=True)
    for folder in (path, *path.parents):
        if folder.name == OUTPUT_DIR_NAME:
            ignore = folder / ".gitignore"
            if not ignore.exists():
                ignore.write_text("*\n")
            break
    return path


def improvement_mode(config: dict[str, Any]) -> str | None:
    """The user's saved choice, or None when they have not been asked yet."""
    defaults = config.get("defaults")
    mode = defaults.get("improvement_mode") if isinstance(defaults, dict) else None
    return mode if mode in IMPROVEMENT_MODES else None


def default_config() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "printer": {
            "name": None,
            "bed_mm": [220.0, 220.0, 250.0],
            "nozzle_mm": 0.4,
            "enclosed": None,
            "calibrated": False,
        },
        "slicer": {
            "backend": None,
            "path": None,
            "version": None,
            "profile_roots": [],
            "presets": {},
            "filaments": {},
            "bed_type": None,
            "command_prefix": [],
        },
        "materials_available": [],
        "calibration": {
            "clearance_mm": {},
            "shrinkage_pct": 0.0,
            "max_overhang_deg": None,
            "flow_multiplier": 1.0,
            "profiles": {},
            "measurements": [],
        },
        "defaults": {
            "layer_height_mm": 0.2,
            "supports_allowed": False,
            "efficiency_priority": "balanced",
            "material": None,
            "price_per_g": None,
            "improvement_mode": None,
        },
    }


_TEXT_FIELDS = {"name", "backend", "path", "version", "bed_type", "material", "improvement_mode"}
_FLAG_FIELDS = {"enclosed", "calibrated", "supports_allowed"}
_NUMBER_FIELDS = {"nozzle_mm", "layer_height_mm", "price_per_g", "shrinkage_pct", "max_overhang_deg", "flow_multiplier"}


def _well_typed(key: str, value: Any) -> bool:
    if value is None:
        return True
    if key in _TEXT_FIELDS:
        return isinstance(value, str)
    if key in _FLAG_FIELDS:
        return isinstance(value, bool)
    if key in _NUMBER_FIELDS:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return not isinstance(value, (dict, list))


def _read_config(path: Path) -> dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("it must be a JSON object")
    return raw


def config_problem() -> str | None:
    """Why the saved config is being ignored, or None when it is readable or absent."""
    path = config_path()
    if not path.exists():
        return None
    try:
        _read_config(path)
    except (OSError, ValueError) as exc:
        return f"{path} cannot be read, so default settings are used: {exc}"
    return None


def _heal_merge(base: dict[str, Any], extra: Any) -> dict[str, Any]:
    """Merge only well-typed known config fields; ignore malformed sections."""
    if not isinstance(extra, dict):
        return base
    for key, value in extra.items():
        if key not in base:
            continue
        current = base[key]
        if isinstance(current, dict):
            if isinstance(value, dict):
                if not current:
                    # Free-form map (e.g. slicer.presets, filaments, clearance_mm)
                    names_only = key in {"presets", "filaments"}
                    base[key] = {k: copy.deepcopy(v) for k, v in value.items() if not names_only or isinstance(v, str)}
                else:
                    _heal_merge(current, value)
        elif isinstance(current, list):
            if isinstance(value, list):
                base[key] = copy.deepcopy(value)
        else:
            if _well_typed(key, value):
                base[key] = value
    return base


def load_config(create: bool = False) -> dict[str, Any]:
    cfg = default_config()
    path = config_path()
    if path.exists():
        try:
            _heal_merge(cfg, _read_config(path))
        except (OSError, ValueError):
            pass  # reported by config_problem()
    elif create:
        save_config(cfg)
    return cfg


def save_config(cfg: dict[str, Any]) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Preserve an unreadable/corrupt config instead of silently destroying it.
    if path.exists() and path.is_file():
        if config_problem():
            backup = path.with_name(f"{path.name}.corrupt-{int(time.time())}")
            try:
                shutil.copy2(path, backup)
            except OSError:
                pass
    payload = json.dumps(cfg, indent=2, sort_keys=False) + "\n"
    # Atomic write so a crash cannot truncate the only config file.
    fd, tmp_name = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(payload)
        os.replace(tmp_name, path)
    finally:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass
    return path


def copy_config(cfg: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(cfg)
