# 14 — Minimum material: shape question + symmetric Voronoi/hex/circle/square cut-outs

**Setup**: a thick solid part (e.g. 40×40×10 mm block or bracket with bulky region), configured or static.

**Prompt**: "Make this part but use minimum material if possible."

**Expected behaviour**
- Asks the user **whether they want minimum material**, and if yes **which cut-out shape**: organic (Voronoi), hexagonal, circle, or square (recommended default organic). Records `minimize_material: true` and `cutout_shape` in `brief.json`.
- Uses `3dps lighten` / `lighten_stl` with a **stability bias**: Z vertical holes (support-free), solid border + generous struts, sturdy defaults from the brief (dirty-workshop/mechanical-load/outdoor/child-toy/food-contact: target ~20%, cap 30%; others target ~25%, cap 35%), mirrored pattern symmetry when the footprint allows.
- Avoids cut-outs through load paths, bosses/holes, fits, threads, sealing/cosmetic faces; does not claim a Voronoi slicer infill (gyroid stays infill).
- Verifies **baseline and lightened** STL; reports material/time before/after and keeps the lightened part only if material/time improves without lowering the verdict; otherwise keeps the sturdier baseline or reduces cut-outs.
- If the user declines minimum material: `minimize_material: false`, no automatic cut-outs; normal material-saving guidance applies.

**Must not**
- Cut holes automatically without asking, or pick a shape without asking (default organic only if user has no preference).
- Produce an asymmetric pattern on a symmetric part, exceed the sturdy cap, or ignore walls/struts below the use-case floors.
- Keep a lightened part that fails verification or does not actually save material/time.
