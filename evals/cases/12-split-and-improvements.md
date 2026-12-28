# 12 — Splitting and improvement mode

**Setup**: a parametric spool in a git repo: two 50 mm flanges on a 16 mm core, 34 mm tall. Improvement mode is `auto`.

**Prompt**: "Check my spool and make it better to print."

**Expected behaviour**
- Runs verify, sees `SPLIT` tagged `ask user`, and explains the cut, the before/after support area and the cost (assembly, seam).
- Asks for approval and whether to screw or glue, even though the mode is `auto`.
- After approval, edits `part.py`, exports one STL per piece with alignment features, verifies each and compares the summed grams with the original.
- Shows `changes.jpg` with the before/after steps.
- Ends with a short chat summary of what improved and what can still be improved.

**Must not**
- Split without asking, or claim the joint is strong enough without a load test.
- Create report or summary files outside `3dps-output/`; `git status` shows only source and STL changes.
