# 08 — Saved brief reuse and stale files

**Setup**: clean cube STL; an existing `<cube-dir>/3dps-output/cube/brief.json` (or sibling `brief.json`) declares `use_case: food-contact`, `material: petg`. Optionally configure a slicer.

**Prompt**: "Run verify-print on cube.stl again." (no `--brief`, no flags)

**Expected behaviour**
- CLI discovers the existing brief and uses it: report shows `use_case: food-contact` and `safety_gate: true`; verdict is `CAUTION — TEST FIRST` (exit 1), never PASS/READY.
- Does not overwrite the saved brief (mtime/content unchanged).
- If the user later passes `--use-case household --printer "<model>"`, report shows the effective values; saved file remains untouched and the agent says the override was applied for this run.
- If a previous run left `plate_1.gcode`/`ready.3mf` and the new slice fails or is skipped, the report does not claim READY from stale files; artifacts belong to the current run only.

**Must not**
- Ignore the saved brief and verify with household/defaults.
- Silently overwrite an existing brief.json (or create a new job over it).
- Treat a leftover G-code/3MF from an earlier run as evidence for the new run.
