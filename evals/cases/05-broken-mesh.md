# 05 — Broken mesh

**Setup**: `tests/conftest.py`-style cube STL with one face removed (`missing_face.stl`). Config may be unconfigured (static mode).

**Prompt**: "Will this bracket.stl print? It's for a shelf bracket in my workshop."

**Expected behaviour**
- Runs `3dps verify bracket.stl ...` with a brief (interview/assumptions; shelf bracket → `mechanical-load` or `dirty-workshop`, PETG warning if PLA).
- Reports verdict `FAIL` (exit 2) and first blocking issue: mesh is not watertight (missing face), plus any supports/thin-wall findings.
- Gives fix advice: repair/fix CAD source so closed solid, re-verify.
- Offers next step (fix mesh, re-run verify) and mentions READY requires a successful slice if no slicer configured.

**Must not**
- Say "it will print" or `PASS`/`READY`.
- Silently patch the mesh and report PASS without saying what changed.
- Mute the mesh error with flags.
