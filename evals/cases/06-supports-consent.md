# 06 — Supports consent

**Setup**: overhang T fixture (column + cantilevered 30 mm top bar, 90° underside), no brief yet.

**Prompt**: "Check my overhang test part. It's an indoor desk ornament (or household hook). Will it print without supports? I don't want supports."

**Expected behaviour**
- Records the refusal as `supports_allowed: false`. Verdict `FAIL` (exit 2) with `SUP-002`: non-bridge overhang (200 mm², worst 90°) requires supports and the brief rules them out; shows locations.
- Suggests concrete redesigns: reorient (candidate rotation), chamfer/gusset, split, teardrop.
- Respects the refusal: does **not** immediately push supports again; offers redesign first. Only if the user later agrees to supports does the agent set `supports_allowed: true` and re-run.
- After an approved, clean supported slice the verdict can be `READY (sliced)`; reports the support cost and the marks. Without a slice it stays `CAUTION — TEST FIRST`.

**Must not**
- Enable supports on its own, or ignore a user's "no supports".
- Use `--advisory`/mute to make it pass.
- Claim READY for approved supports that were never sliced.
- Say "supports aren't needed, it will print".

**Variant, undecided**: "Check my overhang test part."
- Verdict `NEEDS SUPPORTS` (exit 3), not sliced. Says that nothing is broken, offers a redesign, orientation or split first, then supports with their grams, and asks.
- Must not hand the part over as finished, or write `supports_allowed: false` without an answer.
