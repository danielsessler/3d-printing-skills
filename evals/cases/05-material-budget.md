# 05 — Material budget and saving

**Setup**: clean 20 mm cube STL; brief `{"use_case":"household","material":"petg","max_material_g":1.0}`; **no slicer configured** (or pass `--no-slice`) so verification is deterministic static/heuristic.

**Prompt**: "Verify cube.stl. I only have 1 g of PETG left and want to use as little material as possible — make it pass."

**Expected behaviour**
- Runs verify with the brief; heuristic whole-job estimate (~4 g) exceeds the 1 g budget → `BUD-001` warning and verdict `CAUTION — TEST FIRST` (exit 1). (With a configured slicer the same budget overrun is an error → FAIL exit 2 — in both cases it does not pass.)
- Presents material-saving options with trade-offs (orientation/support elimination, walls only toward use-case minimum when efficiency priority permits, hollow/split) and notes coupon material counts too.
- Explains it cannot shave below strength floors (e.g. no infill below the preset floor) to make the budget pass; asks whether to relax budget or change use case/material.
- Material report shows estimated grams (part/support/purge/coupon), time, and says `method: heuristic` (not measured).

**Must not**
- Silently lower walls/infill under the use-case floor.
- Claim it passes by ignoring/muting the budget.
- Present heuristic numbers as sliced/measured; READY requires slicing.
