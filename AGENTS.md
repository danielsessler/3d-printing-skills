# Agent notes for working in this repo

- Python engine lives in `skills/setup-3d-printing/package/src/threedps/` (import name `threedps`, console command `3dps`; package name cannot start with a digit in Python).
- Skills are portable `SKILL.md` folders under `skills/`. Keep them generic: never hardcode a printer, slicer install path, or user's hardware. Hardware/slicer presets come from `setup-3d-printing` detection and user config (`~/.config/3d-printing-skills/config.json`).
- Data tables: `skills/setup-3d-printing/package/src/threedps/data/{materials,use_cases}.json`. Keep values conservative, labelled as heuristics, and cite confidence where relevant.
- User-level state paths use env overrides `THREEDPS_CONFIG_DIR`, `THREEDPS_DATA_DIR`, `THREEDPS_VENV` (must start with a letter for shells). Tests isolate them via `tests/conftest.py`.
- Run tests: `.venv/bin/pytest` (dev venv). First setup: `uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e skills/setup-3d-printing/package pytest`.
- The bundled `scripts/setup.py` must stay stdlib-only; it creates the user-level venv and installs the package.
- Design agreements (from grilling session): FDM-only v1; verdict tiers FAIL / CAUTION — TEST FIRST / PASS (static) / READY (sliced); safety gates cap at CAUTION and never certify; material-saving pass is required in both make-stl and verify-print and never goes below use-case strength floors; supports avoided by default, allowed only on brief confirmation with cost counted; calibration overrides always beat defaults; no global usage log.
- Do not edit meshes to pass checks; fix parametric source and re-verify. Do not mute warnings without user consent.
