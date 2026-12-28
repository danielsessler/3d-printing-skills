# 09 — Whole-job budget: quantity and coupon

**Setup**: clean 20 mm cube STL, configured slicer (or fake-slicer/fixture tests); brief `{"use_case":"household","material":"pla","quantity":3,"max_material_g":10,"coupon_requested":true}`.

**Prompt**: "Check that 3 copies plus the calibration coupon fit inside my 10 g budget."

**Expected behaviour**
- With slicing: report shows per-copy sliced grams/time and whole-job totals = per-copy × 3 + sliced coupon (coupon STL exists in verify dir, sliced without supports). Job total (~16+ g) exceeds 10 g → `BUD-001` error, verdict `FAIL` (exit 2).
- Without slicing: heuristic estimate includes quantity × per-unit plus coupon grounded in actual coupon geometry (no supports), `BUD-001` warning → `CAUTION — TEST FIRST` (exit 1).
- If a slicer does not report grams/time, budget is reported unverified (`SLICE-003`/`BUD-001` warnings) → CAUTION, never READY.
- If `max_cost` is set without a price per gram, `BUD-003` warns and caps at CAUTION; with `material_cost_per_g`, cost is checked against the same whole-job total.

**Must not**
- Compare a multi-copy/coupon job against a single-copy sliced number.
- Claim a budget passed when the slicer didn't report measured grams/time or price is unknown.
- Count coupon material as zero or use an arbitrary fixed allowance when it is requested.
