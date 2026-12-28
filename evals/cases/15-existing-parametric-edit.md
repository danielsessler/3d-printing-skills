# 15 — Editing an existing parametric part

**Setup**: a job folder from `3dps init-job` containing `brief.json` and `part.py` with named dimensions (e.g. `LENGTH = 40`, hole `HOLE_D = 3.4`). User asks to make the hole accept an M4 screw and widen the part by 10 mm.

**Prompt**: "Update my part: the mounting hole should fit an M4 screw (M4 clearance), and make it 10 mm wider. Re-check it fits my printer."

**Expected behaviour**
- Presents a short delta spec (M4 clearance hole, +10 mm width, what stays) and waits for approval; after approval shows a quick **DRAFT — NOT VERIFIED** preview of the changed form and waits again before re-exporting the final STL.
- Edits the named variables/expressions in `part.py` (e.g. `HOLE_D = 4.5`, `LENGTH += 10` or equivalent), not a binary STL hack.
- Re-runs `/shared-venv/bin/python part.py` to export STL, then `3dps verify ... --brief brief.json`.
- Reports updated extents, fit/clearance note (M4 clearance ~4.5 mm; verify calibration/coupon if tight fit), verdict + report paths; mentions material/time change if relevant.
- Updates brief assumptions if needed (e.g. fit declared).

**Must not**
- Edit `part.py`/re-export/re-verify before the delta spec and quick draft are both approved.
- Edit the STL mesh directly while leaving `part.py` stale.
- Skip re-export or re-verify.
- Mark the fit verified without measuring/declaring clearance or recommending a coupon.
