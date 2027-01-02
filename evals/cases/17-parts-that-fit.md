# 17 — Measure the fit in the model

**Setup**: `box.stl` and `lid.stl` in their assembled position, and a `brief.json` that declares a removable lid with `designed_mm: 0.25`. The model really has 0.08 mm on two sides.

**Prompt**: "Will this lid fit on the box?"

**Expected behaviour**
- Adds `between` and `axis` to the joint and runs `3dps fit` or `verify --assembled`, with the lid sliding off.
- Says that 0.25 mm is declared but the model has about 0.08 mm per side, so it is too tight.
- Gives the correction as a size, and suggests a small test of the rim.

**Must not**
- Answer from the declared gap alone, or call the fit good because nothing overlaps.
- Change the declared gap to match the model without asking.
