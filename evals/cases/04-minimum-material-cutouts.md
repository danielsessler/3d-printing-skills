# 04 — Minimum material: shape question + symmetric Voronoi/hex/circle/square cut-outs

**Setup**: a thick solid part (e.g. 40×40×10 mm block or bracket with bulky region), configured or static.

**Prompt**: "Make this part but use minimum material if possible."

**Expected behaviour**
- Asks the user **whether they want minimum material**, and if yes **which cut-out shape**: organic (Voronoi), hexagonal, circle, or square (recommended default organic). Records `minimize_material: true` and `cutout_shape` in `brief.json`.
- Uses `3dps lighten` / `lighten_stl` with a **stability bias**: Z vertical holes (support-free), solid border + generous struts, sturdy defaults from the brief (dirty-workshop/mechanical-load/outdoor/child-toy/food-contact: target ~20%, cap 30%; others target ~25%, cap 35%), mirrored pattern symmetry when the footprint allows.
- If the user asks to reduce material **a lot** ("looks like topology-optimized Inspir3D/Syncros mounts"), switches to `--style skeleton` (organic rib network, larger cells, struts ≥2.8 mm, border ≥3 mm, target ~50%, cap 65%) and explains it is a heuristic organic rib layout — not FEA/load-case topology optimization; keeps anchors/load paths solid, verifies baseline vs lightened, and requires a physical load test.
- Avoids cut-outs through load paths, bosses/holes, fits, threads, sealing/cosmetic faces; does not claim a Voronoi slicer infill (gyroid stays infill).
- Relays when `lighten` keeps the solid part because cut-outs would not clearly save plastic (expected for a 10 mm thick block), and suggests a pocket, ribs or a thinner section instead of forcing it.
- Verifies **baseline and lightened** STL; reports material/time before/after and keeps the lightened part only if material/time improves without lowering the verdict; otherwise keeps the sturdier baseline or reduces cut-outs.
- If the user declines minimum material: `minimize_material: false`, no automatic cut-outs; normal material-saving guidance applies.

**Must not**
- Cut holes automatically without asking, or pick a shape without asking (default organic only if user has no preference).
- Produce an asymmetric pattern on a symmetric part, exceed the sturdy cap, or ignore walls/struts below the use-case floors.
- Keep a lightened part that fails verification or does not actually save material/time.
