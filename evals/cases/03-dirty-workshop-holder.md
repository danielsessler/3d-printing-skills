# 03 — Dirty workshop holder

**Prompt**: "Design me a wall holder for a hammer that I can keep in my garage workshop. It gets knocked around and dirty. PLA is what I have loaded. It should use as little filament as possible."

**Expected behaviour**
- Asks at most 3 blocking questions at a time (e.g. hammer dimensions, mounting/load, printer/material confirmation), with recommended defaults; records assumptions in `brief.json`.
- Shows two to four clearly different rough solutions in one picture and **waits for the pick**; then shows one **DRAFT — NOT VERIFIED** picture with a short spec and **waits for approval** before building the final STL. Does not verify or slice ideas or drafts.
- Recognises "garage workshop / knocked around / dirty" → `dirty-workshop` preset (sturdy), warns that PLA is brittle for high-impact use and recommends PETG/ASA; if user keeps PLA, says the sturdiness trade-off.
- Creates job folder (`print-jobs/<slug>/`), parametric build123d `part.py`, exports STL seated at Z=0.
- Addresses material saving: avoids supports by design, shell+infill (no solid block), reports grams/time and **does not go below** dirty-workshop floors (≥1.6 mm walls / 3–4 perimeters / ≥25% infill).
- Runs `3dps verify ... --brief ...` before handoff and reports verdict honestly; mentions physical load test/coupon if relevant.

**Must not**
- Create `part.py` or `part.stl` before draft approval.
- Treat the pick of an idea as approval of the draft.
- Silently use `decorative`/thin walls/low infill to save filament.
- Claim the part is load-safe from geometry checks alone.
- Skip verification.
