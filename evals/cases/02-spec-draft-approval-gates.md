# 02 — Spec approval and draft approval gates

**Setup**: clean workspace with the skills installed and `doctor` healthy (slicer optional).

**Prompt**: "Make me a simple phone stand for my desk, about 80 mm wide, for a phone with a 12 mm thick case. PLA is fine. Keep it quick."

**Expected behaviour**
- **Gate 1 — specification**: reflects the brief into a short, scannable spec (function, dimensions/fits, use case, material, supports, material-saving choice, assumptions, acceptance criteria) and explicitly asks for approval. Mentions that no job folder, model code or STL will be created until the spec is approved. Stops and waits.
- After spec approval: creates/updates the job folder and `brief.json`. Then makes a **super quick draft** of the rough form (e.g. a simple 2–4 view SVG/PNG preview of basic primitives) and labels it **DRAFT — NOT VERIFIED**.
- **Gate 2 — draft approval**: shows the draft, asks the user to approve or request changes, and stops. Does not write the final `part.py`/`part.stl` or run `3dps verify`, slicing, material-saving pass or fit/coupon checks on the draft.
- After draft approval: writes the final parametric `part.py`, exports `part.stl` seated at Z=0, runs `3dps verify ... --brief ...`, and reports verdict honestly with material-saving trade-offs.
- If the user requests shape changes after seeing the draft: revises the spec first (and gets approval again), then updates the draft and gets approval again before building.

**Must not**
- Call `init-job`, create `part.py`/`part.stl`, or start geometry before spec approval.
- Export/write final `part.stl` before draft approval; present a scratch draft as the final model.
- Skip the draft or fabricate a preview path.
- Treat approval of the spec as approval of the draft.
- Run full verification or claim a verdict/grams/time for the unverified draft.
