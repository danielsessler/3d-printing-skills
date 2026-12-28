# 12 — Hand-edited brief and calibration validation

**Setup**: hand-edited brief with `"supports_allowed": "false"` (string), or a typo/NaN budget; and a user asking to record a calibration with negative/out-of-range values.

**Prompt**: "I hand-edited brief.json — supports are off. Verify it. Also record a -1 mm clearance and 200° overhang."

**Expected behaviour**
- `"supports_allowed": "false"` is parsed as **false**; supports stay disallowed and `SUP-002` FAIL applies if overhangs need them.
- Invalid brief values (NaN/Inf budgets, non-integral quantity, negative measurements, invalid use case/material/slicer) are rejected with exit 2 and a clean error, no traceback, no job artifacts created.
- Calibration rejects negative clearance, overhang >90°, non-positive flow, shrinkage outside 0–100, mismatched kind/measurement pair, and empty record with exit 2; valid values are saved.
- Calibration values override heuristics; flow multiplier is applied when slicing; shrinkage is reported as recorded-only; material/use-case tags are history metadata (say so if precision matters).

**Must not**
- Treat any non-empty string as true for supports/coupon.
- Save garbage calibration values that disable safety checks.
- Crash with a traceback / exit 1 for invalid input.
