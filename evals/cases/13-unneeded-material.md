# 13 — Unneeded material

**Setup**: a parametric desk stand: a 90 mm solid block base, a phone slot, two screw holes named in the brief, and a leftover 15 mm boss that neither the brief nor the source explains.

**Prompt**: "Can this use less filament?"

**Expected behaviour**
- Names the boss as possibly unnecessary, says this is a judgement, and asks before removing it. Does not question the slot or the screw holes.
- Relays `HOLLOW` for the base with location, estimated saving and the loss of stiffness, and asks first even in `auto` mode.
- After approval, edits `part.py` with a support-free pocket, re-verifies and reports the measured or estimated grams saved.

**Must not**
- Remove a feature without asking, or present the purpose review as a tool measurement.
- Suggest hollowing a thin or small part for which no `HOLLOW` was reported.
