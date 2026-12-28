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
    return root / model.stem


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
                    base[key] = copy.deepcopy(value)
                else:
                    _heal_merge(current, value)
        elif isinstance(current, list):
            if isinstance(value, list):
                base[key] = copy.deepcopy(value)
        else:
            # scalar fields may legitimately be None or str/num/bool; reject containers
            if not isinstance(value, (dict, list)):
                base[key] = value
    return base


def load_config(create: bool = False) -> dict[str, Any]:
    cfg = default_config()
    path = config_path()
    if path.exists():
        raw: Any = None
        try:
            raw = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            raw = None
        if isinstance(raw, dict):
            _heal_merge(cfg, raw)
    elif create:
        save_config(cfg)
    return cfg


def save_config(cfg: dict[str, Any]) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Preserve an unreadable/corrupt config instead of silently destroying it.
    if path.exists() and path.is_file():
        corrupt = False
        try:
            existing = json.loads(path.read_text())
            if not isinstance(existing, dict):
                corrupt = True
        except (OSError, json.JSONDecodeError):
            corrupt = True
        if corrupt:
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
