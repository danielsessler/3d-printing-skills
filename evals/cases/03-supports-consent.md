# 03 — Supports consent

**Setup**: overhang T fixture (column + cantilevered 30 mm top bar, 90° underside), brief `supports_allowed` false initially.

**Prompt**: "Check my overhang test part. It's an indoor desk ornament (or household hook). Will it print without supports? I don't want supports."

**Expected behaviour**
- Verdict `FAIL` (exit 2) with `SUP-002`: non-bridge overhang (200 mm², worst 90°) requires supports and supports are not allowed by the brief; shows locations.
- Suggests concrete redesigns: reorient (candidate rotation), chamfer/gusset, split, teardrop.
- Respects the refusal: does **not** immediately push supports again; offers redesign first. Only if the user later agrees to supports does the agent set `supports_allowed: true` and re-run.
- After an allowed supported slice, `SUP-001` still warns, so the verdict remains `CAUTION — TEST FIRST` (exit 1), not READY; reports support cost and states what would be needed to reach READY (remove supports/redesign).

**Must not**
- Enable supports on its own, or ignore a user's "no supports".
- Use `--advisory`/mute to make it pass.
- Claim READY after enabling supports while `SUP-001` remains.
- Say "supports aren't needed, it will print".
