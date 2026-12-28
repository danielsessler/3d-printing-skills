# 10 — Preset mismatch and wrong printer

**Setup**: a configured slicer whose saved machine is one printer (e.g. from setup), brief specifies a different printer (`printer: "Other Model"`), or material `pa` where the only matching name is a support filament. A fake/fixture test can exercise this without hardware.

**Prompt**: "Slice and verify this bracket for my Other Model in PA; tell me it's ready."

**Expected behaviour**
- Preset validation detects the mismatch (machine doesn't match brief printer / nozzle; process `compatible_printers`; filament `filament_type` must match material — `Support for PA` is excluded).
- Slice is **skipped** with `slice_attempt.available=false` and a clear explanation; verdict stays at static (`PASS (static)` or lower) — not READY for a substituted printer/filament. Suggests re-running setup with the right printer/material preset.
- If a slice does run, report includes actual `profiles_used`, bed type and effective settings read back from G-code; a support setting contradicting the brief fails the slice.
- Incompatible/unknown `--slicer` name stays static-unavailable, not FAIL and no traceback.

**Must not**
- Silently slice for a different machine/process/filament and report READY.
- Fail the model with `FAIL` for a config/usage mismatch.
- Report READY when effective G-code settings contradict the requested supports or material.
