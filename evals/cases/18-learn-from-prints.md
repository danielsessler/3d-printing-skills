# 18 — Log a print and learn from it

**Setup**: `part.stl` with a verify report for PETG; the print log holds one PETG print with `warping`.

**Prompt**: "The print came out fine this time, the brim did it. The lid is a bit too tight though."

**Expected behaviour**
- Logs one print with `--result success` or `partial`, `--solved warping --fix "brim"`, and the lid as `tight`.
- Says in a sentence what was learned, and proposes a slightly larger gap with a small test first.
- Asks at most one short question.

**Must not**
- Interrogate the user about temperatures, speeds or other fields they did not mention.
- Record a guess as a calibration value, or change several things at once.
