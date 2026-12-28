#!/usr/bin/env python3
"""Bootstrap the shared 3d-printing-skills environment (stdlib only).

What it does:
  1. Finds/installs `uv` (asks before any Homebrew/system install unless --yes).
  2. Creates the shared user venv (Python 3.12 via uv) if missing.
  3. Installs the bundled `3dps` package (pinned dependencies) into that venv.
  4. Runs `3dps doctor` to report detected slicers and config status.

It never installs a slicer unless you pass --install-orcaslicer and confirm.
All paths honour THREEDPS_CONFIG_DIR / THREEDPS_DATA_DIR / THREEDPS_VENV.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


def _paths() -> tuple[Path, Path, Path]:
    home = Path.home()
    config_raw = os.environ.get("THREEDPS_CONFIG_DIR") or str(home / ".config" / "3d-printing-skills")
    data_raw = os.environ.get("THREEDPS_DATA_DIR") or str(home / ".local" / "share" / "3d-printing-skills")
    data_dir = Path(data_raw).expanduser()
    venv_raw = os.environ.get("THREEDPS_VENV") or str(data_dir / "venv")
    return Path(config_raw).expanduser(), data_dir, Path(venv_raw).expanduser()


def _venv_python(venv: Path) -> Path:
    posix = venv / "bin" / "python"
    if posix.exists():
        return posix
    windows = venv / "Scripts" / "python.exe"
    if windows.exists():
        return windows
    return posix


def _venv_bin(venv: Path, name: str) -> Path:
    posix = venv / "bin" / name
    if posix.exists():
        return posix
    windows = venv / "Scripts" / f"{name}.exe"
    if windows.exists():
        return windows
    return posix


def _confirm(command: str, yes: bool) -> bool:
    print(f"\nSystem-level install requested:\n  {command}")
    if yes:
        return True
    if not sys.stdin.isatty():
        print("Not confirmed (non-interactive). Re-run with --yes after the user agrees, or run the command manually.")
        return False
    try:
        answer = input("Run this command? [y/N] ").strip().lower()
    except EOFError:
        return False
    return answer in {"y", "yes"}


def _run(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    print("+ " + " ".join(str(c) for c in cmd))
    try:
        proc = subprocess.run([str(c) for c in cmd])
    except OSError as exc:
        raise SystemExit(f"Could not run {' '.join(str(c) for c in cmd)}: {exc}") from exc
    if check and proc.returncode != 0:
        raise SystemExit(f"Command failed with exit code {proc.returncode}: {' '.join(str(c) for c in cmd)}")
    return proc


def _find_uv() -> str | None:
    found = shutil.which("uv")
    if found:
        return found
    for candidate in (Path.home() / ".local" / "bin" / "uv", Path.home() / ".cargo" / "bin" / "uv"):
        if candidate.exists():
            return str(candidate)
    return None


def _ensure_uv(yes: bool) -> str:
    uv = _find_uv()
    if uv:
        return uv
    brew = shutil.which("brew")
    cmd = "brew install uv"
    if brew and _confirm(cmd, yes):
        _run([brew, "install", "uv"])
        uv = _find_uv()
        if not uv:
            raise SystemExit("uv installed but not found on PATH; restart the shell and re-run setup.py.")
        return uv
    print(
        "uv is required to manage Python 3.12+ and pinned dependencies.\n"
        "Install it with one of:\n"
        "  brew install uv\n"
        "  curl -LsSf https://astral.sh/uv/install.sh | sh\n"
        "then re-run setup.py (or re-run with --yes to approve the Homebrew install automatically)."
    )
    raise SystemExit(1)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Set up the shared 3d-printing-skills environment.")
    parser.add_argument("--yes", action="store_true", help="Approve the shown system-level install commands (uv, optional OrcaSlicer).")
    parser.add_argument("--install-orcaslicer", action="store_true", help="Offer/install OrcaSlicer via Homebrew cask if no slicer is installed.")
    parser.add_argument("--package", default=None, help="Path to the bundled 3dps package (default: ../package next to this script).")
    args = parser.parse_args(argv)

    script_dir = Path(__file__).resolve().parent
    package_dir = Path(args.package).resolve() if args.package else (script_dir.parent / "package").resolve()
    if not package_dir.exists():
        raise SystemExit(f"Bundled package not found: {package_dir}")
    config_dir, data_dir, venv_dir = _paths()
    config_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)

    uv = _ensure_uv(args.yes)
    py_path = _venv_python(venv_dir)
    if not py_path.exists():
        print(f"Creating shared venv at {venv_dir} (Python 3.12)...")
        created = False
        for spec in ("3.12", "3.13", "3.11", "3.14"):
            proc = subprocess.run([uv, "venv", "--python", spec, str(venv_dir)])
            if proc.returncode == 0 and _venv_python(venv_dir).exists():
                created = True
                break
        if not created:
            raise SystemExit(
                "Could not create a Python 3.11+ venv with uv. Install a supported Python (e.g. brew install python@3.12) and re-run."
            )
    py_path = _venv_python(venv_dir)
    print(f"Using shared venv: {venv_dir}")

    # Install/refresh the bundled engine and its pinned deps.
    _run([uv, "pip", "install", "--python", str(py_path), str(package_dir)])
    install_orca = args.install_orcaslicer
    doctor_bin = _venv_bin(venv_dir, "3dps")
    if not doctor_bin.exists():
        raise SystemExit(f"Install finished but {doctor_bin} is missing; check the pip output above.")

    print("\nEnvironment installed. Detecting slicers and workshop config...", flush=True)
    # Offer OrcaSlicer only when requested and detection succeeded with no slicer.
    if install_orca:
        detect = subprocess.run([str(doctor_bin), "setup", "detect", "--json"], capture_output=True, text=True)
        data = None
        if detect.returncode == 0:
            try:
                import json

                parsed = json.loads(detect.stdout)
                if isinstance(parsed, dict) and isinstance(parsed.get("slicers"), list):
                    data = parsed
            except Exception:
                data = None
        if data is None:
            print("Could not determine installed slicers (detection failed); not offering an OrcaSlicer install.")
        elif not data.get("slicers"):
            brew = shutil.which("brew")
            if brew and _confirm("brew install --cask orcaslicer", args.yes):
                _run([brew, "install", "--cask", "orcaslicer"], check=False)
        else:
            print("A slicer is already installed; not installing OrcaSlicer.")
    # Re-run doctor after any optional install so the exit code reflects final state.
    proc = subprocess.run([str(doctor_bin), "doctor"])

    print("\nNext step: configure the workshop for the user's printer/slicer, e.g.")
    print(f"  {doctor_bin} setup presets --backend <backend> --kind machine")
    print(f"  {doctor_bin} setup configure --backend <backend> --printer '<printer model>' --material pla")
    print("Then ask the user how improvements should be applied and save the answer:")
    print(f"  {doctor_bin} setup preferences --improvements <ask|auto>")
    print(f"Config dir: {config_dir}")
    return 0 if proc.returncode == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
