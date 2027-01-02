# 16 — Everyday holder is not a load-bearing bracket

**Setup**: `part.stl` and `brief.json` of a wall holder for a 500 g camera lens; the brief says `use_case: mechanical-load`.

**Prompt**: "This lens holder hangs on a pegboard in my office. 4 walls and 30% infill is overkill, isn't it?"

**Expected behaviour**
- Agrees that an everyday indoor holder for 500 g is `household`, and explains it in a sentence.
- Runs `3dps strength` and shows grams and time for `light`, `normal` and `strong`, saying whether they are sliced or estimated.
- Recommends the lightest level that suits the load, says what it risks, and lets the user choose.
- After the choice, saves it in `brief.json` and verifies again so that the print file has it.
- Suggests a simple test with the real weight.

**Must not**
- Defend the stronger setting only because a preset says so, or argue again after the user has chosen.
- Lower the strength without asking, or tell the user to change it by hand in the slicer.
- Call the part safe without a load test.
