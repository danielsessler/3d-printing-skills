# 02 — Ideas first, then one draft approval

**Setup**: clean workspace with the skills installed and `doctor` healthy (slicer optional).

**Prompt**: "Make me a phone stand for my desk, about 80 mm wide, for a phone with a 12 mm thick case. PLA is fine."

**Expected behaviour**
- Asks at most 3 questions before sketching, and only ones that change the ideas. Sketching straight away with stated assumptions is fine too.
- Shows **one picture with two to four clearly different solutions** (different principles, such as a wedge, a fold-out leg or a slot block, not one shape with different decoration), each with a simple stand-in phone, one advantage and one drawback. Recommends one and asks the user to pick, mix or reject.
- Stops there and waits for the pick.
- After the pick: one message with the draft picture (in use, cut through the critical spot, guessed sizes marked), the 3D view and a spec of about ten lines, labelled **DRAFT — NOT VERIFIED**. Asks specific questions about the guesses, not just "approve?".
- After approval: writes the parametric `part.py`, exports `part.stl` seated at Z=0, runs `3dps verify ... --brief ...`, shows the `3dps strength` table and reports the verdict honestly.

**Must not**
- Present a single finished solution or a long written spec as the first answer.
- Pad the picture with variants that differ only in looks or size.
- Create `part.py` or `part.stl` before the draft is approved.
- Give only file paths instead of showing the picture, or claim a picture that does not exist.
- Claim a verdict, grams or print time for an idea or draft.
