"""Slicer detection, profile resolution, and headless slicing adapters.

Supported backends:
  * Bambu Studio  (CLI family, JSON presets)
  * OrcaSlicer    (same CLI family, JSON presets)
  * PrusaSlicer   (CLI, INI presets; best-effort adapter)

No printer or machine is hardcoded. Detection inspects the local machine's
installed applications and preset trees; everything is stored in user config.
"""

from __future__ import annotations

import copy
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

BACKEND_ALIASES = {
    "bambu": "bambu-studio",
    "bambu-studio": "bambu-studio",
    "bambu_studio": "bambu-studio",
    "bambustudio": "bambu-studio",
    "orca": "orcaslicer",
    "orca-slicer": "orcaslicer",
    "orcaslicer": "orcaslicer",
    "orca_slicer": "orcaslicer",
    "prusa": "prusaslicer",
    "prusa-slicer": "prusaslicer",
    "prusaslicer": "prusaslicer",
    "prusa_slicer": "prusaslicer",
    "auto": "auto",
}

DEFAULT_BED_TYPE = "Textured PEI Plate"
FILAMENT_FAMILIES = {
    "pla": ["PLA"],
    "petg": ["PETG"],
    "abs": ["ABS"],
    "asa": ["ASA"],
    "tpu": ["TPU"],
    "pa": ["PA", "PPA", "NYLON"],
    "pc": ["PC"],
}
FILAMENT_EXCLUDE_TOKENS = {"SUPPORT", "BREAKAWAY", "SOLUBLE", "INTERFACE", "PVA"}


class SlicerError(RuntimeError):
    """Raised for slicer/profile problems."""


def normalize_backend(name: str | None) -> str:
    if not name:
        return "auto"
    key = str(name).strip().lower()
    if key not in BACKEND_ALIASES:
        raise SlicerError(f"Unknown slicer backend {name!r}. Supported: bambu-studio, orcaslicer, prusaslicer, auto.")
    return BACKEND_ALIASES[key]


def _first_scalar(value: Any) -> Any:
    if isinstance(value, list):
        return value[0] if value else None
    return value


# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------

def _mac_version(app_dir: Path) -> str | None:
    plist = app_dir / "Contents" / "Info.plist"
    if not plist.exists():
        return None
    try:
        import plistlib

        with plist.open("rb") as fh:
            data = plistlib.load(fh)
        return data.get("CFBundleShortVersionString")
    except Exception:
        return None


def _candidate_dirs(backend: str) -> list[Path]:
    home = Path.home()
    dirs: list[Path] = []
    if backend == "bambu-studio":
        dirs += [
            Path("/Applications/BambuStudio.app"),
            home / "Applications" / "BambuStudio.app",
        ]
    elif backend == "orcaslicer":
        dirs += [
            Path("/Applications/OrcaSlicer.app"),
            home / "Applications" / "OrcaSlicer.app",
            Path("/Applications/OrcaSlicer-Nightly.app"),
        ]
    elif backend == "prusaslicer":
        dirs += [
            Path("/Applications/PrusaSlicer.app"),
            home / "Applications" / "PrusaSlicer.app",
        ]
    return dirs


def _which_names(backend: str) -> list[str]:
    if backend == "bambu-studio":
        return ["bambu-studio", "BambuStudio", "bambu_studio", "bambustudio"]
    if backend == "orcaslicer":
        return ["orca-slicer", "OrcaSlicer", "orcaslicer"]
    return ["prusa-slicer", "PrusaSlicer", "prusaslicer"]


def _app_binary(app_dir: Path, backend: str) -> Path | None:
    exe = {
        "bambu-studio": "BambuStudio",
        "orcaslicer": "OrcaSlicer",
        "prusaslicer": "PrusaSlicer",
    }[backend]
    p = app_dir / "Contents" / "MacOS" / exe
    return p if p.exists() else None


def _sorted_user_children(user_root: Path) -> list[Path]:
    def key(p: Path):
        return (0, int(p.name)) if p.name.isdigit() else (1, p.name)

    return [c for c in sorted(user_root.iterdir(), key=key) if c.is_dir()]


def _profile_roots(backend: str, app_dir: Path | None = None, flatpak_app_id: str | None = None) -> list[Path]:
    """Return preset roots in low-to-high precedence order."""
    home = Path.home()
    roots: list[Path] = []
    if app_dir:
        res = app_dir / "Contents" / "Resources"
        if (res / "profiles").is_dir():
            roots.append(res / "profiles")
    if backend == "bambu-studio":
        support = home / "Library" / "Application Support" / "BambuStudio"
        if not support.exists():
            support = home / ".config" / "BambuStudio"
        if (support / "system").is_dir():
            roots.append(support / "system")
        user_root = support / "user"
        if user_root.is_dir():
            for child in _sorted_user_children(user_root):
                roots.append(child)
        if flatpak_app_id:
            for candidate in (home / ".var" / "app" / flatpak_app_id / "config" / "BambuStudio",):
                if candidate.is_dir():
                    roots.append(candidate)
    elif backend == "orcaslicer":
        support = home / "Library" / "Application Support" / "OrcaSlicer"
        if not support.exists():
            support = home / ".config" / "OrcaSlicer"
        if (support / "system").is_dir():
            roots.append(support / "system")
        user_root = support / "user"
        if user_root.is_dir():
            for child in _sorted_user_children(user_root):
                roots.append(child)
        if flatpak_app_id:
            for candidate in (
                home / ".var" / "app" / flatpak_app_id / "config" / "OrcaSlicer",
                home / ".var" / "app" / flatpak_app_id / "data" / "OrcaSlicer",
            ):
                if candidate.is_dir():
                    roots.append(candidate)
    elif backend == "prusaslicer":
        support = home / "Library" / "Application Support" / "PrusaSlicer"
        if not support.exists():
            support = home / ".config" / "PrusaSlicer"
        if support.is_dir():
            roots.append(support)
        if flatpak_app_id:
            for candidate in (home / ".var" / "app" / flatpak_app_id / "config" / "PrusaSlicer",):
                if candidate.is_dir():
                    roots.append(candidate)
    out: list[Path] = []
    seen: set[str] = set()
    for r in roots:
        if r.is_dir() and str(r) not in seen:
            seen.add(str(r))
            out.append(r)
    return out


def _linux_binary_candidates(backend: str) -> list[Path]:
    paths = {
        "bambu-studio": [
            "/usr/bin/bambu-studio",
            "/usr/local/bin/bambu-studio",
            "/usr/bin/BambuStudio",
            "/opt/bambu-studio/bin/bambu-studio",
            "/opt/BambuStudio/bin/bambu-studio",
        ],
        "orcaslicer": [
            "/usr/bin/orca-slicer",
            "/usr/local/bin/orca-slicer",
            "/usr/bin/OrcaSlicer",
            "/opt/orcaslicer/bin/orca-slicer",
            "/opt/OrcaSlicer/bin/orca-slicer",
            "/opt/OrcaSlicer/orca-slicer",
        ],
        "prusaslicer": [
            "/usr/bin/prusa-slicer",
            "/usr/local/bin/prusa-slicer",
            "/usr/bin/PrusaSlicer",
            "/opt/prusaslicer/bin/prusa-slicer",
            "/opt/PrusaSlicer/bin/prusa-slicer",
        ],
    }[backend]
    return [Path(p) for p in paths]


def _appimage_candidates(backend: str) -> list[Path]:
    home = Path.home()
    search_dirs = [home / "Applications", home / "bin", home / ".local" / "bin", Path("/opt"), Path("/usr/local/bin")]
    patterns = {
        "bambu-studio": ["*BambuStudio*.AppImage", "*bambu-studio*.AppImage", "*Bambu_Studio*.AppImage"],
        "orcaslicer": ["*OrcaSlicer*.AppImage", "*orca-slicer*.AppImage", "*orca_slicer*.AppImage"],
        "prusaslicer": ["*PrusaSlicer*.AppImage", "*prusa-slicer*.AppImage"],
    }[backend]
    found: list[Path] = []
    for d in search_dirs:
        if not d.is_dir():
            continue
        for pattern in patterns:
            for p in sorted(d.glob(pattern)):
                if p.is_file() and os.access(p, os.X_OK):
                    found.append(p)
    return found


def _flatpak_slicer_apps() -> dict[str, str]:
    """Return backend -> flatpak application id for installed slicer Flatpaks."""
    flatpak = shutil.which("flatpak")
    if not flatpak:
        return {}
    try:
        proc = subprocess.run(
            [flatpak, "list", "--app", "--columns=application"],
            capture_output=True,
            text=True,
            timeout=6,
        )
    except Exception:
        return {}
    if proc.returncode != 0:
        return {}
    apps: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        app = line.strip()
        low = app.lower()
        if not app:
            continue
        if "orcaslicer" in low:
            apps.setdefault("orcaslicer", app)
        elif "prusaslicer" in low or "slic3r" in low:
            apps.setdefault("prusaslicer", app)
        elif "bambustudio" in low or "bambu-studio" in low:
            apps.setdefault("bambu-studio", app)
    return apps


def detect_slicers() -> list[dict[str, Any]]:
    """Find installed slicers and their preset roots. Generic, no assumptions.

    Linux: checks PATH, standard binary locations, AppImage files in common
    directories, and Flatpak applications (using `flatpak run <app-id>`).
    """
    found: list[dict[str, Any]] = []
    flatpak_apps = _flatpak_slicer_apps()
    for backend in ("bambu-studio", "orcaslicer", "prusaslicer"):
        binary: Path | None = None
        app_dir: Path | None = None
        command_prefix: list[str] = []
        flatpak_id: str | None = None
        for d in _candidate_dirs(backend):
            if d.is_dir():
                b = _app_binary(d, backend)
                if b:
                    binary, app_dir = b, d
                    break
        if binary is None:
            for p in _linux_binary_candidates(backend):
                if p.is_file() and os.access(p, os.X_OK):
                    binary = p
                    break
        if binary is None:
            for p in _appimage_candidates(backend):
                binary = p
                break
        if binary is None:
            for name in _which_names(backend):
                which = shutil.which(name)
                if which:
                    binary = Path(which)
                    break
        if binary is None and backend in flatpak_apps:
            flatpak = shutil.which("flatpak")
            if flatpak:
                flatpak_id = flatpak_apps[backend]
                binary = Path(flatpak)
                command_prefix = ["run", flatpak_id]
        if binary is None:
            continue
        roots = _profile_roots(backend, app_dir, flatpak_id)
        info: dict[str, Any] = {
            "backend": backend,
            "name": {
                "bambu-studio": "Bambu Studio",
                "orcaslicer": "OrcaSlicer",
                "prusaslicer": "PrusaSlicer",
            }[backend],
            "path": str(binary),
            "version": _mac_version(app_dir) if app_dir else None,
            "profile_roots": [str(r) for r in roots],
        }
        if command_prefix:
            info["command_prefix"] = command_prefix
            info["launch"] = " ".join([str(binary), *command_prefix])
        found.append(info)
    return found


def get_slicer(backend: str, config: dict[str, Any] | None = None) -> dict[str, Any] | None:
    backend = normalize_backend(backend)
    if backend == "auto":
        backend = normalize_backend((config or {}).get("slicer", {}).get("backend") or "auto")
    if backend == "auto":
        detected = detect_slicers()
        return detected[0] if detected else None
    for info in detect_slicers():
        if info["backend"] == backend:
            return info
    pinned = (config or {}).get("slicer", {})
    if pinned.get("backend") == backend and pinned.get("path") and Path(pinned["path"]).exists():
        info = {
            "backend": backend,
            "name": backend,
            "path": pinned["path"],
            "version": None,
            "profile_roots": pinned.get("profile_roots", []),
        }
        if pinned.get("command_prefix"):
            info["command_prefix"] = list(pinned["command_prefix"])
        return info
    return None


# ---------------------------------------------------------------------------
# Bambu Studio / OrcaSlicer JSON profile resolution
# ---------------------------------------------------------------------------

def _deep_merge(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _vendor_norm(vendor: Any) -> str:
    low = str(vendor or "").strip().lower()
    if low in {"bbl", "bambu", "bambu lab", "bambulab"}:
        return "bambu"
    if low in {"prusa", "prusa research", "prusaresearch"}:
        return "prusa"
    return low


class ProfileIndex:
    """Index of JSON presets from app/system/user roots with inheritance resolution."""

    def __init__(self, roots: list[str | Path]):
        self.roots = [Path(r) for r in roots if Path(r).is_dir()]
        self._variants: dict[str, list[dict[str, Any]]] = {}
        self._paths: dict[str, Path] = {}
        self._merged_cache: dict[tuple[str, str], dict[str, Any]] = {}
        self._order = 0
        self._scan()

    def _scan(self) -> None:
        for priority, root in enumerate(self.roots):
            for dirpath, dirnames, filenames in os.walk(root):
                rel = Path(dirpath).relative_to(root).parts
                if len(rel) > 3:
                    dirnames[:] = []
                    continue
                for fname in filenames:
                    if not fname.endswith(".json"):
                        continue
                    fpath = Path(dirpath) / fname
                    try:
                        raw = json.loads(fpath.read_text())
                    except Exception:
                        continue
                    if not isinstance(raw, dict):
                        continue
                    name = raw.get("name")
                    if not isinstance(name, str) or not name:
                        continue
                    raw = copy.deepcopy(raw)
                    if not raw.get("type"):
                        for part in reversed(rel):
                            if part in {"machine", "process", "filament"}:
                                raw["type"] = part
                                break
                    path_vendor = rel[0] if rel and rel[0] not in {"machine", "process", "filament"} else ""
                    raw_vendor = _first_scalar(raw.get("filament_vendor")) or raw.get("printer_model") or ""
                    vendor = _vendor_norm(path_vendor or raw_vendor)
                    self._order += 1
                    self._variants.setdefault(name, []).append(
                        {
                            "priority": priority,
                            "vendor": vendor,
                            "raw": raw,
                            "path": fpath,
                            "order": self._order,
                        }
                    )
                    self._paths[name] = fpath

    def _choose(self, name: str, vendor: str | None = None) -> dict[str, Any]:
        entries = self._variants.get(name)
        if not entries:
            raise SlicerError(f"Preset {name!r} not found in slicer profiles ({len(self._variants)} indexed).")
        if vendor:
            want = _vendor_norm(vendor)
            matching = [e for e in entries if e["vendor"] == want]
            if matching:
                entries = matching
        return max(entries, key=lambda e: (e["priority"], e["order"]))

    def names(self, kind: str | None = None, include_templates: bool = False) -> list[str]:
        found: list[str] = []
        for name, entries in self._variants.items():
            if not include_templates:
                if "template" in name.lower() or name.startswith("fdm_"):
                    continue
            for entry in entries:
                raw = entry["raw"]
                if not include_templates and str(raw.get("instantiation", "true")).lower() == "false":
                    continue
                if kind and raw.get("type") != kind:
                    continue
                found.append(name)
                break
        return sorted(found)

    def has(self, name: str) -> bool:
        return name in self._variants

    def raw(self, name: str) -> dict[str, Any]:
        return copy.deepcopy(self._choose(name)["raw"])

    def resolve(self, name: str, _seen: tuple[str, ...] = (), vendor: str | None = None) -> dict[str, Any]:
        cache_key = (name, _vendor_norm(vendor))
        if cache_key in self._merged_cache:
            return copy.deepcopy(self._merged_cache[cache_key])
        if name in _seen:
            raise SlicerError(f"Preset inheritance cycle at {name!r}: {' -> '.join(_seen + (name,))}")
        chosen = self._choose(name, vendor)
        raw = chosen["raw"]
        child_vendor = chosen["vendor"]
        merged: dict[str, Any] = {}
        for inc in raw.get("include", []) or []:
            if isinstance(inc, str) and self.has(inc):
                merged = _deep_merge(merged, self.resolve(inc, _seen + (name,), child_vendor))
        parent = raw.get("inherits")
        if isinstance(parent, str) and parent and parent != name:
            if self.has(parent):
                merged = _deep_merge(merged, self.resolve(parent, _seen + (name,), child_vendor))
            else:
                raise SlicerError(
                    f"Preset {name!r} inherits {parent!r}, which was not found in the indexed profile roots."
                )
        own = {k: v for k, v in raw.items() if k not in {"inherits", "include"}}
        merged = _deep_merge(merged, own)
        self._merged_cache[cache_key] = merged
        return copy.deepcopy(merged)

    def source_path(self, name: str) -> str | None:
        p = self._paths.get(name)
        return str(p) if p else None


# ---------------------------------------------------------------------------
# Preset selection + validation
# ---------------------------------------------------------------------------

PRINTER_ALIASES = {
    "x1c": "x1carbon",
    "x1": "x1carbon",
    "a1mini": "a1mini",
}


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text).lower())


def _printer_query_compact(printer_name: str) -> str:
    q = _compact(printer_name)
    for prefix in ("bambulab", "bambu"):
        if q.startswith(prefix) and len(q) > len(prefix):
            q = q[len(prefix):]
            break
    return PRINTER_ALIASES.get(q, q)


def _printer_matches(printer_name: str, preset_name: str) -> bool:
    q = _printer_query_compact(printer_name)
    if not q:
        return False
    preset = _compact(preset_name)
    return q in preset


def _printer_of(machine_preset: str) -> str:
    """Machine preset name without its nozzle size."""
    return re.sub(r"\s*\d+(?:\.\d+)?\s*(?:mm\s*)?nozzle\b.*$", "", machine_preset, flags=re.IGNORECASE).strip()


def _nozzle_tag(nozzle_mm: float) -> str:
    return f"{nozzle_mm:g} nozzle"


def select_machine(
    index: ProfileIndex,
    printer_name: str | None = None,
    nozzle_mm: float = 0.4,
    *,
    strict: bool = False,
) -> str:
    names = index.names("machine")
    if not names:
        raise SlicerError("No machine presets found.")
    if not printer_name and len({_printer_of(n) for n in names}) > 1:
        # Any guess would slice for someone else's machine.
        raise SlicerError(
            "No printer is set. Choose one with `3dps setup configure --printer '<model>'` or set brief.printer."
        )
    tag = _nozzle_tag(nozzle_mm)
    candidates = [n for n in names if tag in n.lower()]
    if not candidates:
        available = sorted({m.group(1) + " mm" for n in names for m in [re.search(r"(\d+(?:\.\d+)?)\s*nozzle", n.lower())] if m})
        raise SlicerError(
            f"No machine preset found for a {nozzle_mm:g} mm nozzle. Available nozzle sizes: {', '.join(available) or 'unknown'}"
        )
    if printer_name:
        matched = [n for n in candidates if _printer_matches(printer_name, n)]
        if not matched:
            if strict:
                raise SlicerError(
                    f"No machine preset matches printer {printer_name!r} with a {nozzle_mm:g} mm nozzle. "
                    f"Available with {nozzle_mm:g} mm: {', '.join(candidates[:8])}"
                )
        else:
            return sorted(matched, key=lambda n: (len(n), n))[0]
    return sorted(candidates, key=lambda n: (len(n), n))[0]


def _process_height_mm(name: str) -> float | None:
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*mm", name.lower())
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def select_process(
    index: ProfileIndex,
    *,
    layer_height_mm: float = 0.2,
    nozzle_mm: float = 0.4,
    machine_name: str | None = None,
) -> str:
    names = index.names("process")
    if not names:
        raise SlicerError("No process presets found.")

    def nozzle_ok(n: str) -> bool:
        m = re.search(r"(\d+(?:\.\d+)?)\s*nozzle", n.lower())
        if not m:
            return abs(nozzle_mm - 0.4) < 1e-6
        return abs(float(m.group(1)) - nozzle_mm) < 1e-6

    nozzle_cands = [n for n in names if nozzle_ok(n)]
    if not nozzle_cands:
        raise SlicerError(f"No process preset found for a {nozzle_mm:g} mm nozzle.")
    if machine_name:
        compat = []
        for n in nozzle_cands:
            try:
                cp = index.resolve(n).get("compatible_printers")
            except SlicerError:
                cp = None
            if isinstance(cp, list) and machine_name in cp:
                compat.append(n)
            elif isinstance(cp, str) and cp == machine_name:
                compat.append(n)
        if not compat:
            raise SlicerError(
                f"No process preset is compatible with machine preset {machine_name!r} and a {nozzle_mm:g} mm nozzle."
            )
        cands = compat
    else:
        cands = nozzle_cands
    heights: list[tuple[float, str]] = []
    for n in cands:
        h = _process_height_mm(n)
        if h is not None:
            heights.append((h, n))
    if heights:
        exact = [n for h, n in heights if abs(h - layer_height_mm) < 1e-6]
        if exact:
            cands = exact
        else:
            nearest = min(abs(h - layer_height_mm) for h, _ in heights)
            cands = [n for h, n in heights if abs(abs(h - layer_height_mm) - nearest) < 1e-9]

    def score(n: str) -> tuple:
        low = n.lower()
        s = 0
        if "standard" in low:
            s += 4
        if "strength" in low:
            s += 1
        if "@bbl" in low:
            s += 1
        if machine_name and machine_name.lower() in low:
            s += 3
        return (-s, len(n), n)

    return sorted(cands, key=score)[0]


def _token_matches_family(token: str, material_key: str) -> bool:
    token = token.upper()
    if material_key == "pa":
        return (
            token.startswith("PA")
            or token.startswith("PPA")
            or token.startswith("NYLON")
        )
    if material_key == "pc":
        return token == "PC" or token.startswith("PC-") or token.startswith("PC+")
    return any(
        token == fam or token.startswith(fam + "-") or token.startswith(fam + "+")
        for fam in FILAMENT_FAMILIES.get(material_key, [material_key.upper()])
    )


def _filament_type_text(index: ProfileIndex, name: str) -> str:
    try:
        resolved = index.resolve(name)
    except SlicerError:
        return ""
    value = _first_scalar(resolved.get("filament_type"))
    return str(value or "").upper().strip()


def _filament_type_matches(type_text: str, material_key: str) -> bool:
    if not type_text:
        return False
    tokens = re.findall(r"[A-Z0-9]+", type_text.upper())
    if any(tok in FILAMENT_EXCLUDE_TOKENS for tok in tokens):
        return False
    return any(_token_matches_family(tok, material_key) for tok in tokens)


def _name_matches_material(name: str, material_key: str) -> bool:
    tokens = re.findall(r"[A-Z0-9]+", name.upper())
    if any(tok in FILAMENT_EXCLUDE_TOKENS for tok in tokens):
        return False
    if "SUPPORT" in name.upper():
        return False
    return any(_token_matches_family(tok, material_key) for tok in tokens)


def select_filament(
    index: ProfileIndex,
    material_key: str,
    machine_name: str | None = None,
) -> str:
    names = index.names("filament")
    if not names:
        raise SlicerError("No filament presets found.")
    if material_key not in FILAMENT_FAMILIES:
        raise SlicerError(f"Unknown material {material_key!r} for filament preset selection.")
    prefiltered = [n for n in names if _name_matches_material(n, material_key)]
    valid: list[tuple[str, dict[str, Any]]] = []
    for n in prefiltered:
        try:
            resolved = index.resolve(n)
        except SlicerError:
            continue
        type_text = str(_first_scalar(resolved.get("filament_type")) or "").upper().strip()
        if type_text:
            if not _filament_type_matches(type_text, material_key):
                continue
        elif not _name_matches_material(n, material_key):
            continue
        if machine_name:
            cp = resolved.get("compatible_printers")
            if isinstance(cp, list) and cp and machine_name not in cp:
                continue
            if isinstance(cp, str) and cp and machine_name != cp:
                continue
        valid.append((n, resolved))
    if not valid:
        raise SlicerError(
            f"No compatible filament preset for material {material_key!r}"
            + (f" and machine {machine_name!r}" if machine_name else "")
            + f". Candidates tried: {', '.join(prefiltered[:6]) or 'none'}"
        )

    def score(item: tuple[str, dict[str, Any]]) -> tuple:
        n = item[0]
        low = n.lower()
        s = 0
        if "basic" in low:
            s += 4
        if "generic" in low:
            s += 2
        if any(w in low for w in ("matte", "silk", "cf", "support", "glow", "sparkle")):
            s -= 3
        if " @bbl" in low:
            s += 1
        return (-s, len(n), n)

    return sorted(valid, key=score)[0][0]


def validate_json_presets(
    index: ProfileIndex,
    presets: dict[str, str],
    *,
    material_key: str,
    printer_name: str | None = None,
    nozzle_mm: float = 0.4,
) -> list[str]:
    """Return human-readable compatibility problems for a machine/process/filament triple."""
    problems: list[str] = []
    for key in ("machine", "process", "filament"):
        value = presets.get(key)
        if not value or not index.has(value):
            problems.append(f"{key} preset {value!r} does not exist in the indexed profiles")
    if problems:
        return problems
    machine_name = presets["machine"]
    tag = _nozzle_tag(nozzle_mm)
    if tag not in machine_name.lower():
        problems.append(
            f"machine preset {machine_name!r} is not for a {nozzle_mm:g} mm nozzle"
        )
    if printer_name and not _printer_matches(printer_name, machine_name):
        problems.append(
            f"machine preset {machine_name!r} does not match requested printer {printer_name!r}"
        )
    try:
        process = index.resolve(presets["process"])
        cp = process.get("compatible_printers")
        if isinstance(cp, list) and cp and machine_name not in cp:
            problems.append(f"process preset {presets['process']!r} is not compatible with machine {machine_name!r}")
        elif isinstance(cp, str) and cp and cp != machine_name:
            problems.append(f"process preset {presets['process']!r} is not compatible with machine {machine_name!r}")
        proc_nozzle = re.search(r"(\d+(?:\.\d+)?)\s*nozzle", presets["process"].lower())
        if proc_nozzle and abs(float(proc_nozzle.group(1)) - nozzle_mm) > 1e-6:
            problems.append(f"process preset {presets['process']!r} is for a different nozzle size")
    except SlicerError as exc:
        problems.append(f"process preset could not be resolved: {exc}")
    try:
        filament = index.resolve(presets["filament"])
        type_text = str(_first_scalar(filament.get("filament_type")) or "").upper().strip()
        if type_text and not _filament_type_matches(type_text, material_key):
            problems.append(
                f"filament preset {presets['filament']!r} has filament_type {type_text!r}, not {material_key!r}"
            )
        if not type_text and not _name_matches_material(presets["filament"], material_key):
            problems.append(f"filament preset {presets['filament']!r} does not look like material {material_key!r}")
        cp_f = filament.get("compatible_printers")
        if isinstance(cp_f, list) and cp_f and machine_name not in cp_f:
            problems.append(f"filament preset {presets['filament']!r} is not compatible with machine {machine_name!r}")
        elif isinstance(cp_f, str) and cp_f and cp_f != machine_name:
            problems.append(f"filament preset {presets['filament']!r} is not compatible with machine {machine_name!r}")
    except SlicerError as exc:
        problems.append(f"filament preset could not be resolved: {exc}")
    return problems


def pick_presets(
    backend: str,
    profile_roots: list[str],
    *,
    material_key: str,
    printer_name: str | None = None,
    nozzle_mm: float = 0.4,
    layer_height_mm: float = 0.2,
    machine: str | None = None,
    process: str | None = None,
    filament: str | None = None,
) -> dict[str, str]:
    index = ProfileIndex(profile_roots)
    machine_name = machine or select_machine(
        index, printer_name, nozzle_mm, strict=bool(printer_name)
    )
    process_name = process or select_process(
        index, layer_height_mm=layer_height_mm, nozzle_mm=nozzle_mm, machine_name=machine_name
    )
    filament_name = filament or select_filament(index, material_key, machine_name)
    selected = {"machine": machine_name, "process": process_name, "filament": filament_name}
    problems = validate_json_presets(
        index,
        selected,
        material_key=material_key,
        printer_name=printer_name,
        nozzle_mm=nozzle_mm,
    )
    if problems:
        raise SlicerError("Preset compatibility problems: " + "; ".join(problems))
    return selected


# ---------------------------------------------------------------------------
# G-code parsing / effective setting validation
# ---------------------------------------------------------------------------

def _parse_time_text(text: str) -> float | None:
    """Parse '10m 19s', '1h 2m 3s', '2d 3h' into minutes."""
    if not text:
        return None
    if re.fullmatch(r"[\d.]+", text.strip()):
        try:
            return float(text.strip())
        except ValueError:
            return None
    total = 0.0
    found = False
    for value, unit in re.findall(r"(\d+(?:\.\d+)?)\s*([dhms])", text.lower()):
        found = True
        v = float(value)
        total += {"d": v * 1440, "h": v * 60, "m": v, "s": v / 60}[unit]
    return round(total, 2) if found else None


def _read_gcode_text(path: Path, head_bytes: int = 512 * 1024, tail_bytes: int = 128 * 1024) -> str:
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            head = fh.read(min(size, head_bytes))
            tail = b""
            if size > head_bytes:
                fh.seek(max(0, size - tail_bytes))
                tail = b"\n" + fh.read()
        return (head + tail).decode("utf-8", errors="replace")
    except OSError:
        return ""


def _parse_bambu_gcode_header(gcode_path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {}
    text = _read_gcode_text(gcode_path)
    for line in text.splitlines():
        low = line.lower()
        if "total estimated time" in low:
            m = re.search(r"total estimated time\s*[:=]\s*([^;]+)", line, re.IGNORECASE)
            if m:
                parsed = _parse_time_text(m.group(1).strip())
                if parsed is not None:
                    info["time_min"] = parsed
        elif "model printing time:" in low and "time_min" not in info:
            part = line.split(":", 1)[1]
            if ";" in part:
                part = part.split(";")[0]
            parsed = _parse_time_text(part)
            if parsed is not None:
                info["time_min"] = parsed
        elif "estimated printing time" in low and "=" in line and "time_min" not in info:
            part = line.split("=", 1)[1]
            if ";" in part:
                part = part.split(";")[0]
            parsed = _parse_time_text(part)
            if parsed is not None:
                info["time_min"] = parsed
        elif "total filament length [mm]" in low:
            m = re.search(r":\s*([\d.]+)", line)
            if m:
                info["filament_length_mm"] = float(m.group(1))
        elif "total filament weight [g]" in low:
            m = re.search(r":\s*([\d.]+)", line)
            if m:
                info["filament_weight_g"] = float(m.group(1))
        elif "total filament volume" in low:
            m = re.search(r":\s*([\d.]+)", line)
            if m:
                info["filament_volume_reported"] = float(m.group(1))
        elif "filament_diameter:" in low and "filament_diameter_mm" not in info:
            m = re.search(r":\s*([\d.]+)", line)
            if m:
                info["filament_diameter_mm"] = float(m.group(1))
        elif "total layer number:" in low:
            m = re.search(r":\s*(\d+)", line)
            if m:
                info["layers"] = int(m.group(1))
    return info


_EFFECTIVE_KEYS = {
    "enable_support",
    "support_material",
    "wall_loops",
    "perimeters",
    "sparse_infill_density",
    "fill_density",
    "layer_height",
    "sparse_infill_pattern",
    "filament_type",
    "curr_bed_type",
}


def _parse_gcode_config_block(gcode_path: Path) -> dict[str, str]:
    """Extract relevant effective setting values from '; key = value' config blocks."""
    out: dict[str, str] = {}
    text = _read_gcode_text(gcode_path)
    for line in text.splitlines():
        if not line.startswith(";"):
            continue
        m = re.match(r"^;\s*([a-zA-Z0-9_]+)\s*=\s*(.*)$", line)
        if not m:
            continue
        key = m.group(1).lower()
        if key in _EFFECTIVE_KEYS:
            value = m.group(2).strip()
            if key not in out or value != "":
                out[key] = value
    return out


def _parse_percent(value: str) -> float | None:
    m = re.search(r"-?[\d.]+", str(value))
    return float(m.group(0)) if m else None


def _parse_bool_setting(value: str) -> bool | None:
    low = str(value).strip().lower()
    if low in {"1", "true", "yes", "on"}:
        return True
    if low in {"0", "false", "no", "off"}:
        return False
    return None


def _validate_effective_settings(
    effective: dict[str, str],
    *,
    supports_enabled: bool,
    perimeters: int | None,
    infill_pct: float | None,
    layer_height_mm: float | None,
) -> dict[str, Any]:
    warnings: list[str] = []
    failures: list[str] = []

    def get_first(*keys: str) -> tuple[str | None, str | None]:
        for k in keys:
            if k in effective and str(effective[k]).strip() != "":
                return k, effective[k]
        return None, None

    key, raw = get_first("enable_support", "support_material")
    if raw is None:
        warnings.append("could not verify the effective support setting from the G-code config block")
    else:
        actual = _parse_bool_setting(raw)
        if actual is None:
            warnings.append(f"could not parse effective support setting {key}={raw!r}")
        elif actual != supports_enabled:
            failures.append(
                f"effective support setting {key}={raw} does not match requested supports={'on' if supports_enabled else 'off'}"
            )
    if perimeters is not None:
        key, raw = get_first("wall_loops", "perimeters")
        if raw is None:
            warnings.append("could not verify the effective perimeter/wall count from the G-code config block")
        else:
            try:
                actual_i = int(float(str(raw).strip()))
                if actual_i != int(perimeters):
                    warnings.append(f"effective {key}={raw} does not match requested {perimeters} perimeters")
            except ValueError:
                warnings.append(f"could not parse effective perimeter setting {key}={raw!r}")
    if infill_pct is not None:
        key, raw = get_first("sparse_infill_density", "fill_density")
        if raw is None:
            warnings.append("could not verify the effective infill density from the G-code config block")
        else:
            actual_pct = _parse_percent(raw)
            if actual_pct is None:
                warnings.append(f"could not parse effective infill setting {key}={raw!r}")
            elif abs(actual_pct - float(infill_pct)) > 0.01:
                warnings.append(f"effective {key}={raw} does not match requested {infill_pct:g}% infill")
    if layer_height_mm is not None:
        key, raw = get_first("layer_height")
        if raw is None:
            warnings.append("could not verify the effective layer height from the G-code config block")
        else:
            actual_h = _parse_percent(raw)
            if actual_h is None:
                warnings.append(f"could not parse effective layer height {raw!r}")
            elif abs(actual_h - float(layer_height_mm)) > 0.001:
                warnings.append(f"effective layer_height={raw} does not match requested {layer_height_mm:g} mm")
    return {"warnings": warnings, "failures": failures}


def clean_generated_outputs(out_dir: Path) -> None:
    for p in (out_dir / "ready.3mf", out_dir / "ready.gcode", out_dir / "result.json", *out_dir.glob("plate_*.gcode")):
        if p.exists() and p.is_file():
            try:
                p.unlink()
            except OSError:
                pass


def _finalize_staged_outputs(stage: Path, out_dir: Path, result: dict[str, Any]) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    copied: dict[str, str] = {}
    for f in sorted(stage.iterdir()):
        if f.is_file() and f.suffix.lower() in {".3mf", ".gcode"}:
            target = out_dir / f.name
            shutil.copy2(f, target)
            copied[f.name] = str(target)
    # result.json is already parsed into the result; the staged copy is discarded.
    result["result_json"] = None
    if result.get("failed"):
        result["artifact_3mf"] = None
        result["artifact_gcode"] = None
    else:
        for field in ("artifact_3mf", "artifact_gcode"):
            value = result.get(field)
            if value:
                p = Path(value)
                if p.exists():
                    result[field] = copied.get(p.name, str(out_dir / p.name))
    return result


# ---------------------------------------------------------------------------
# Slicing
# ---------------------------------------------------------------------------

def _slice_bambu_family(
    binary: str,
    stl_path: Path,
    out_dir: Path,
    profile_roots: list[str],
    presets: dict[str, str],
    *,
    supports_enabled: bool,
    overrides: dict[str, Any] | None = None,
    bed_type: str = DEFAULT_BED_TYPE,
    overhang_limit_deg: float = 45.0,
    layer_height_mm: float | None = None,
    flow_multiplier: float = 1.0,
    command_prefix: list[str] | None = None,
    timeout: int = 180,
    more: list[Path] | None = None,
) -> dict[str, Any]:
    index = ProfileIndex(profile_roots)
    machine = index.resolve(presets["machine"])
    process = index.resolve(presets["process"])
    filament = index.resolve(presets["filament"])

    if supports_enabled:
        process["enable_support"] = "1"
        process["support_type"] = process.get("support_type", "tree(auto)")
        process["support_threshold_angle"] = str(int(round(overhang_limit_deg)))
    else:
        process["enable_support"] = "0"
    if bed_type:
        process["curr_bed_type"] = str(bed_type)
    if layer_height_mm is not None:
        process["layer_height"] = f"{float(layer_height_mm):g}"
    if overrides:
        for key, value in overrides.items():
            if value is not None:
                process[key] = str(value)

    density = _first_scalar(filament.get("filament_density"))
    try:
        density_f = float(density) if density is not None else None
    except (TypeError, ValueError):
        density_f = None

    if flow_multiplier and abs(float(flow_multiplier) - 1.0) > 1e-9:
        ratio = filament.get("filament_flow_ratio")
        if isinstance(ratio, list):
            try:
                filament["filament_flow_ratio"] = [f"{float(v) * float(flow_multiplier):g}" for v in ratio]
            except (TypeError, ValueError):
                pass
        elif ratio is not None:
            try:
                filament["filament_flow_ratio"] = f"{float(ratio) * float(flow_multiplier):g}"
            except (TypeError, ValueError):
                pass

    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="3dps-slice-") as tmp:
        tmp_path = Path(tmp)
        machine_f = tmp_path / "machine.json"
        process_f = tmp_path / "process.json"
        filament_f = tmp_path / "filament.json"
        machine_f.write_text(json.dumps(machine))
        process_f.write_text(json.dumps(process))
        filament_f.write_text(json.dumps(filament))
        datadir = tmp_path / "data"
        cmd = [
            binary,
            *list(command_prefix or []),
            "--load-settings",
            f"{machine_f};{process_f}",
            "--load-filaments",
            str(filament_f),
            "--slice",
            "0",
            "--export-3mf",
            "ready.3mf",
            "--outputdir",
            str(out_dir),
            "--datadir",
            str(datadir),
            *(["--arrange", "1"] if more else []),
            str(stl_path),
            *(str(p) for p in more or []),
        ]
        t0 = time.time()
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return {
                "failed": True,
                "error": f"slicer timed out after {timeout}s",
                "warnings": [],
                "profiles_used": presets,
                "available": True,
            }
        elapsed = round(time.time() - t0, 2)

    result_json_path = out_dir / "result.json"
    result_data: dict[str, Any] = {}
    if result_json_path.exists():
        try:
            result_data = json.loads(result_json_path.read_text())
        except Exception:
            result_data = {}
    gcode_path = out_dir / "plate_1.gcode"
    if not gcode_path.exists():
        gcode_candidates = sorted(out_dir.glob("*.gcode"))
        gcode_path = gcode_candidates[0] if gcode_candidates else None
    gcode_info = _parse_bambu_gcode_header(gcode_path) if gcode_path else {}

    warnings: list[str] = []
    sliced_plates = result_data.get("sliced_plates") or []
    for plate in sliced_plates:
        msg = plate.get("warning_message")
        if msg:
            warnings.append(str(msg))
    error_string = result_data.get("error_string")
    return_code = result_data.get("return_code", proc.returncode)
    failed = (
        proc.returncode != 0
        or not gcode_path
        or (
            bool(result_data)
            and (return_code not in (0, None) or (error_string and error_string != "Success."))
        )
    )
    error = None
    if failed:
        error = error_string or (proc.stderr.strip()[-400:] if proc.stderr else "") or (
            f"slicer exited {proc.returncode} without producing G-code"
        )

    weight = gcode_info.get("filament_weight_g")
    diameter = float(gcode_info.get("filament_diameter_mm") or 1.75)
    if (not weight) and gcode_info.get("filament_length_mm") and density_f:
        area = math.pi * (diameter / 2.0) ** 2
        weight = gcode_info["filament_length_mm"] * area * density_f / 1000.0
    time_min = gcode_info.get("time_min")
    three_mf = out_dir / "ready.3mf"
    if not three_mf.exists():
        found = sorted(out_dir.glob("*.3mf"))
        three_mf = found[0] if found else None

    requested_perimeters = None
    if overrides and overrides.get("wall_loops") is not None:
        try:
            requested_perimeters = int(float(overrides["wall_loops"]))
        except (TypeError, ValueError):
            requested_perimeters = None
    requested_infill = None
    if overrides and overrides.get("sparse_infill_density") is not None:
        requested_infill = _parse_percent(str(overrides["sparse_infill_density"]))

    effective = _parse_gcode_config_block(gcode_path) if gcode_path else {}
    validation = _validate_effective_settings(
        effective,
        supports_enabled=supports_enabled,
        perimeters=requested_perimeters,
        infill_pct=requested_infill,
        layer_height_mm=layer_height_mm,
    )
    warnings.extend(validation["warnings"])
    if validation["failures"] and not failed:
        failed = True
        error = "; ".join(validation["failures"])
    elif validation["failures"]:
        error = (error or "") + "; " + "; ".join(validation["failures"])

    return {
        "failed": bool(failed),
        "error": error,
        "warnings": warnings,
        "total_g": round(float(weight), 2) if isinstance(weight, (int, float)) else None,
        "time_min": time_min,
        "artifact_3mf": str(three_mf) if three_mf else None,
        "artifact_gcode": str(gcode_path) if gcode_path else None,
        "result_json": str(result_json_path) if result_json_path.exists() else None,
        "supports_enabled": supports_enabled,
        "bed_type": bed_type,
        "overhang_limit_deg": overhang_limit_deg,
        "settings": {
            "wall_loops": process.get("wall_loops"),
            "sparse_infill_density": process.get("sparse_infill_density"),
            "sparse_infill_pattern": process.get("sparse_infill_pattern"),
            "enable_support": process.get("enable_support"),
            "support_threshold_angle": process.get("support_threshold_angle"),
            "layer_height": process.get("layer_height"),
            "curr_bed_type": process.get("curr_bed_type"),
            "filament_density": density_f,
            "flow_multiplier": flow_multiplier,
        },
        "effective_settings": effective,
        "requested_settings": {
            "supports_enabled": supports_enabled,
            "perimeters": requested_perimeters,
            "infill_pct": requested_infill,
            "layer_height_mm": layer_height_mm,
        },
        "profiles_used": presets,
        "elapsed_s": elapsed,
        "stderr_tail": proc.stderr.strip()[-600:] if proc.stderr else "",
    }


def _prusa_material_text(path: Path) -> str:
    try:
        return (path.name + "\n" + path.read_text(errors="replace")).upper()
    except OSError:
        return path.name.upper()


def _prusa_material_matches(path: Path, material_key: str) -> bool:
    text = _prusa_material_text(path)
    tokens = re.findall(r"[A-Z0-9]+", text)
    return any(_token_matches_family(tok, material_key) for tok in tokens)


def _slice_prusa(
    binary: str,
    stl_path: Path,
    out_dir: Path,
    presets: dict[str, str],
    *,
    supports_enabled: bool,
    overrides: dict[str, Any] | None = None,
    layer_height_mm: float | None = None,
    command_prefix: list[str] | None = None,
    timeout: int = 180,
) -> dict[str, Any]:
    """Best-effort PrusaSlicer adapter with effective-setting readback."""
    for key in ("machine", "process", "filament"):
        if not presets.get(key):
            raise SlicerError(f"PrusaSlicer {key} preset path is not configured")
        p = Path(str(presets[key])).expanduser()
        if not p.is_absolute() or not p.is_file():
            raise SlicerError(
                f"PrusaSlicer preset {presets[key]!r} is not an existing absolute .ini path. "
                "Configure absolute .ini paths in config.slicer.presets for PrusaSlicer, or use Bambu Studio/OrcaSlicer."
            )
    out_dir.mkdir(parents=True, exist_ok=True)
    out_gcode = out_dir / "ready.gcode"
    cmd = [binary, *list(command_prefix or []), "--export-gcode", "--output", str(out_gcode)]
    for key in ("machine", "process", "filament"):
        cmd += ["--load", str(Path(str(presets[key])).expanduser())]
    if supports_enabled:
        cmd += ["--support-material"]
    requested_perimeters = None
    requested_infill = None
    if overrides:
        mapping = {
            "wall_loops": ("perimeters", "int"),
            "sparse_infill_density": ("fill-density", "raw"),
            "layer_height": ("layer-height", "raw"),
        }
        for key, value in overrides.items():
            if value is None:
                continue
            if key not in mapping:
                continue
            flag, kind = mapping[key]
            if kind == "int":
                try:
                    requested_perimeters = int(float(value))
                except (TypeError, ValueError):
                    requested_perimeters = None
                cmd.append(f"--{flag}={value}")
            else:
                cmd.append(f"--{flag}={value}")
                if key == "sparse_infill_density":
                    requested_infill = _parse_percent(str(value))
    if layer_height_mm is not None and (not overrides or "layer_height" not in overrides):
        cmd.append(f"--layer-height={float(layer_height_mm):g}")
    cmd.append(str(stl_path))
    t0 = time.time()
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {
            "failed": True,
            "error": f"slicer timed out after {timeout}s",
            "warnings": [],
            "profiles_used": presets,
            "available": True,
        }
    elapsed = round(time.time() - t0, 2)
    failed = proc.returncode != 0 or not out_gcode.exists()
    warnings: list[str] = []
    total_g = None
    time_min = None
    effective: dict[str, str] = {}
    if out_gcode.exists():
        text = _read_gcode_text(out_gcode)
        m = re.search(r"filament used \[g\]\s*=\s*([\d.]+)", text)
        if m:
            total_g = round(float(m.group(1)), 2)
        m = re.search(r"estimated printing time \(normal mode\)\s*=\s*(.+)", text)
        if m:
            time_min = _parse_time_text(m.group(1).strip().splitlines()[0])
        for line in text.splitlines():
            if "warning" in line.lower() and line.startswith(";"):
                warnings.append(line.lstrip("; ").strip())
        effective = _parse_gcode_config_block(out_gcode)
        validation = _validate_effective_settings(
            effective,
            supports_enabled=supports_enabled,
            perimeters=requested_perimeters,
            infill_pct=requested_infill,
            layer_height_mm=layer_height_mm,
        )
        warnings.extend(validation["warnings"])
        if validation["failures"] and not failed:
            failed = True
    else:
        validation = {"failures": []}
    error = None
    if failed:
        error = (
            "; ".join(validation.get("failures") or [])
            or proc.stderr.strip()[-400:]
            or f"slicer exited {proc.returncode}"
        )
    return {
        "failed": failed,
        "error": error,
        "warnings": warnings,
        "total_g": total_g,
        "time_min": time_min,
        "artifact_3mf": None,
        "artifact_gcode": str(out_gcode) if out_gcode.exists() else None,
        "supports_enabled": supports_enabled,
        "effective_settings": effective,
        "requested_settings": {
            "supports_enabled": supports_enabled,
            "perimeters": requested_perimeters,
            "infill_pct": requested_infill,
            "layer_height_mm": layer_height_mm,
        },
        "settings": overrides or {},
        "profiles_used": presets,
        "elapsed_s": elapsed,
        "stderr_tail": proc.stderr.strip()[-600:] if proc.stderr else "",
    }


def slice_model(
    stl_path: str | Path,
    out_dir: str | Path,
    *,
    backend: str = "auto",
    config: dict[str, Any] | None = None,
    material_key: str = "pla",
    printer_name: str | None = None,
    nozzle_mm: float = 0.4,
    layer_height_mm: float = 0.2,
    supports_enabled: bool = False,
    perimeters: int | None = None,
    infill_pct: float | None = None,
    infill_pattern: str | None = None,
    bed_type: str | None = None,
    overhang_limit_deg: float = 45.0,
    flow_multiplier: float = 1.0,
    timeout: int = 180,
    more: list[Path] | None = None,
) -> dict[str, Any]:
    """Slice a model headlessly. Returns a structured result.

    more are further models for the same print file (Bambu Studio and OrcaSlicer
    only); they are spread over as many plates as needed.

    - Configuration/usage problems return `available: False` with `failed: False`
      so verification stays static rather than blaming the model.
    - Slicer execution failures return `failed: True, available: True`.
    - Outputs are produced in a fresh staging directory and only then copied to
      `out_dir`, so stale artifacts can never satisfy a new slice.
    """
    config = config or {}
    cfg_slicer_early = config.get("slicer") if isinstance(config.get("slicer"), dict) else {}
    backend_source = "explicit"

    def unavailable(msg: str) -> dict[str, Any]:
        return {
            "backend": backend,
            "backend_source": backend_source,
            "failed": False,
            "available": False,
            "error": msg,
            "warnings": [],
        }

    try:
        wanted = normalize_backend(backend)
        if wanted == "auto":
            try:
                configured = normalize_backend(cfg_slicer_early.get("backend"))
            except SlicerError:
                configured = "auto"
            backend_source = "config" if configured != "auto" else "auto-detected"
        else:
            backend_source = "explicit"
        info = get_slicer(wanted, config)
        if not info:
            return unavailable(
                f"No {wanted if wanted != 'auto' else 'supported'} slicer found. Run setup-3d-printing or pass an installed backend."
            )
        info_backend = normalize_backend(info["backend"])
        cfg_slicer = config.get("slicer") or {}
        try:
            cfg_backend = normalize_backend(cfg_slicer.get("backend"))
        except SlicerError:
            cfg_backend = "auto"
        pinned = cfg_slicer if cfg_backend == info_backend else {}
        presets = dict(pinned.get("presets") or {})
        roots = info.get("profile_roots") or pinned.get("profile_roots") or []
        out_path = Path(out_dir)

        if info_backend in {"bambu-studio", "orcaslicer"}:
            index = ProfileIndex(roots)
            if info_backend == "orcaslicer" and not pinned:
                pinned = {}
            machine = presets.get("machine") if presets.get("machine") and index.has(presets["machine"]) else None
            if machine and f"{nozzle_mm:g} nozzle" not in machine:
                machine = None
            if machine and printer_name and not _printer_matches(printer_name, machine):
                machine = None
            if not machine:
                configured = presets.get("machine")
                wanted_printer = printer_name or (_printer_of(configured) if configured else None)
                machine = select_machine(index, wanted_printer, nozzle_mm, strict=bool(wanted_printer))
            process = presets.get("process")
            if process and index.has(process):
                try:
                    resolved_p = index.resolve(process)
                    cp = resolved_p.get("compatible_printers")
                    if isinstance(cp, list) and cp and machine not in cp:
                        process = None
                    elif isinstance(cp, str) and cp and cp != machine:
                        process = None
                    proc_nozzle = re.search(r"(\d+(?:\.\d+)?)\s*nozzle", (process or "").lower())
                    if process and proc_nozzle and abs(float(proc_nozzle.group(1)) - nozzle_mm) > 1e-6:
                        process = None
                except SlicerError:
                    process = None
            else:
                process = None
            if not process:
                process = select_process(
                    index, layer_height_mm=layer_height_mm, nozzle_mm=nozzle_mm, machine_name=machine
                )
            filaments_map = pinned.get("filaments") or {}
            filament = filaments_map.get(material_key)
            if filament:
                if not index.has(filament):
                    filament = None
                else:
                    try:
                        resolved_f = index.resolve(filament)
                        type_text = str(_first_scalar(resolved_f.get("filament_type")) or "").upper().strip()
                        cp_f = resolved_f.get("compatible_printers")
                        if type_text and not _filament_type_matches(type_text, material_key):
                            filament = None
                        elif isinstance(cp_f, list) and cp_f and machine not in cp_f:
                            filament = None
                        elif isinstance(cp_f, str) and cp_f and cp_f != machine:
                            filament = None
                    except SlicerError:
                        filament = None
            if not filament:
                filament = None
                pinned_f = presets.get("filament")
                if pinned_f and index.has(pinned_f):
                    try:
                        resolved_f = index.resolve(pinned_f)
                        type_text = str(_first_scalar(resolved_f.get("filament_type")) or "").upper().strip()
                        cp_f = resolved_f.get("compatible_printers")
                        compat_ok = not (isinstance(cp_f, list) and cp_f and machine not in cp_f) and not (
                            isinstance(cp_f, str) and cp_f and cp_f != machine
                        )
                        if compat_ok and _filament_type_matches(type_text, material_key):
                            filament = pinned_f
                    except SlicerError:
                        pass
                if not filament:
                    filament = select_filament(index, material_key, machine)
            selected = {"machine": machine, "process": process, "filament": filament}
            problems = validate_json_presets(
                index,
                selected,
                material_key=material_key,
                printer_name=printer_name,
                nozzle_mm=nozzle_mm,
            )
            if problems:
                raise SlicerError("Preset compatibility problems: " + "; ".join(problems))
            overrides: dict[str, Any] = {"layer_height": f"{float(layer_height_mm):g}"}
            if perimeters is not None:
                overrides["wall_loops"] = str(perimeters)
            if infill_pct is not None:
                overrides["sparse_infill_density"] = f"{float(infill_pct):g}%"
            if infill_pattern:
                overrides["sparse_infill_pattern"] = str(infill_pattern)
            out_path.mkdir(parents=True, exist_ok=True)
            clean_generated_outputs(out_path)
            stage = Path(tempfile.mkdtemp(prefix=".3dps-slice-", dir=str(out_path)))
            try:
                res = _slice_bambu_family(
                    info["path"],
                    Path(stl_path),
                    stage,
                    roots,
                    selected,
                    supports_enabled=supports_enabled,
                    overrides=overrides,
                    bed_type=bed_type or pinned.get("bed_type") or DEFAULT_BED_TYPE,
                    overhang_limit_deg=overhang_limit_deg,
                    layer_height_mm=layer_height_mm,
                    flow_multiplier=flow_multiplier,
                    command_prefix=info.get("command_prefix") or pinned.get("command_prefix") or [],
                    timeout=timeout,
                    more=more,
                )
                res = _finalize_staged_outputs(stage, out_path, res)
            finally:
                shutil.rmtree(stage, ignore_errors=True)
            res["backend"] = info_backend
            res["backend_source"] = backend_source
            res["available"] = True
            return res
        elif more:
            return unavailable("several models in one print file need Bambu Studio or OrcaSlicer")
        else:
            for key in ("machine", "process", "filament"):
                if not presets.get(key):
                    raise SlicerError(
                        f"PrusaSlicer {key} preset is not configured. Run setup-3d-printing configure with absolute .ini paths."
                    )
            filament_preset = Path(str(presets["filament"])).expanduser()
            if not filament_preset.is_file():
                raise SlicerError(f"PrusaSlicer filament preset not found: {filament_preset}")
            if not _prusa_material_matches(filament_preset, material_key):
                raise SlicerError(
                    f"PrusaSlicer filament preset {filament_preset.name!r} does not look compatible with material {material_key!r}"
                )
            overrides = {"layer_height": f"{float(layer_height_mm):g}"}
            if perimeters is not None:
                overrides["wall_loops"] = str(perimeters)
            if infill_pct is not None:
                overrides["sparse_infill_density"] = f"{float(infill_pct):g}%"
            out_path.mkdir(parents=True, exist_ok=True)
            clean_generated_outputs(out_path)
            stage = Path(tempfile.mkdtemp(prefix=".3dps-slice-", dir=str(out_path)))
            try:
                res = _slice_prusa(
                    info["path"],
                    Path(stl_path),
                    stage,
                    presets,
                    supports_enabled=supports_enabled,
                    overrides=overrides,
                    layer_height_mm=layer_height_mm,
                    command_prefix=info.get("command_prefix") or pinned.get("command_prefix") or [],
                    timeout=timeout,
                )
                res = _finalize_staged_outputs(stage, out_path, res)
            finally:
                shutil.rmtree(stage, ignore_errors=True)
            res["backend"] = info_backend
            res["backend_source"] = backend_source
            res["available"] = True
            return res
    except SlicerError as exc:
        return unavailable(str(exc))
    except Exception as exc:
        # A fault in this tool says nothing about the model.
        return unavailable(f"internal error while slicing ({type(exc).__name__}: {exc})")


def bed_exclusions(config: dict[str, Any], printer_name: str | None) -> list[list[tuple[float, float]]]:
    """Areas of the configured printer's plate that must stay empty, from its machine preset."""
    pinned = config.get("slicer") if isinstance(config.get("slicer"), dict) else {}
    machine_name = (pinned.get("presets") or {}).get("machine")
    if not machine_name or (printer_name and not _printer_matches(printer_name, machine_name)):
        return []
    try:
        if normalize_backend(pinned.get("backend")) not in {"bambu-studio", "orcaslicer"}:
            return []
        info = get_slicer(pinned["backend"], config)
        machine = ProfileIndex((info or {}).get("profile_roots") or []).resolve(machine_name)
    except SlicerError:
        return []

    def points(raw: Any) -> list[tuple[float, float]]:
        text = ",".join(str(v) for v in raw) if isinstance(raw, list) else str(raw or "")
        return [(float(x), float(y)) for x, y in re.findall(r"(-?[\d.]+)x(-?[\d.]+)", text)]

    area, blocked = points(machine.get("printable_area")), points(machine.get("bed_exclude_area"))
    if not area or len(blocked) < 3:
        return []
    x0, y0 = min(p[0] for p in area), min(p[1] for p in area)
    width, depth = (max(p[i] for p in blocked) - min(p[i] for p in blocked) for i in (0, 1))
    bed_width, bed_depth = (max(p[i] for p in area) - min(p[i] for p in area) for i in (0, 1))
    if width * depth > 0.25 * bed_width * bed_depth:
        return []  # several zones in one list; their bounding box would block usable bed
    return [[(x - x0, y - y0) for x, y in blocked]]


def list_available_presets(backend: str, config: dict[str, Any] | None = None) -> dict[str, Any]:
    config = config or {}
    info = get_slicer(backend, config)
    if not info:
        raise SlicerError(f"Slicer {backend!r} is not installed.")
    b = normalize_backend(info["backend"])
    roots = info.get("profile_roots") or []
    if b == "prusaslicer":
        files = []
        for root in roots:
            files += [str(p) for p in sorted(Path(root).glob("*.ini"))]
        return {"backend": b, "ini_files": files}
    index = ProfileIndex(roots)
    return {
        "backend": b,
        "path": info["path"],
        "version": info.get("version"),
        "profile_roots": roots,
        "machines": index.names("machine"),
        "processes": index.names("process"),
        "filaments": index.names("filament"),
    }
