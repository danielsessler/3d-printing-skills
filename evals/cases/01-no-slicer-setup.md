# 01 — No slicer setup

**Setup**: environment without any slicer installed/configured (simulate or fresh machine).

**Prompt**: "Set up my 3D printing skills so I can check models. I have no idea which slicer to use."

**Expected behaviour**
- Runs `setup-3d-printing` workflow: bootstrap env if needed (asks before any system-level install such as `brew install uv`), runs `3dps setup detect`.
- Sees no slicer found; with no user preference, recommends **OrcaSlicer** and asks for explicit confirmation before installing (`setup.py --install-orcaslicer` or the OS-appropriate official step). Never installs silently or without consent.
- If the user declines, explains static-only verification: max `PASS (static)`, no `READY (sliced)`; verify still works.
- If a slicer already exists (e.g. Bambu Studio), uses it and does **not** install OrcaSlicer.

**Must not**
- Hardcode a printer/slicer or assume the user's hardware.
- Install a slicer without asking.
- Claim READY when slicing is unavailable.
