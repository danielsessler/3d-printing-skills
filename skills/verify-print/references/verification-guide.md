# Verification guide

`3dps verify <file> [--brief brief.json]` combines deterministic geometric facts, use-case/material rules, a printlint cross-check, optional lightweight previews, and optional headless slicing.

## Verdicts and exit codes

| Verdict | Exit | Rule |
| --- | --- | --- |
| `FAIL` | 2 | Any error finding: unreadable/broken mesh, bad winding/non-volume, bed overflow (not fixable by 90° rotation), floating components, body count mismatch, no bed contact, supports required but not allowed, walls below the nozzle on >1% of sampled wall area/samples or below the use-case floor on >2%, fit too tight, slice failed, budget exceeded (sliced) |
| `CAUTION — TEST FIRST` | 1 | No errors, but warnings: supports allowed/costed (including `SUP-001` after a supported slice), long bridges, marginal walls, material not ideal, load along Z, service temp near limit, uncalibrated/declared fits, slicer warnings, heuristic/unverified budget overrun, slicer not reporting grams/time, failed thin-wall check, printlint error, safety gate (a ceiling, never a passing grade) |
| `PASS (static)` | 0 | No errors/warnings, slicing not done (no slicer / `--no-slice`) or slice unavailable because presets/config failed validation. Does **not** mean "will print": fit/strength/time not verified |
| `READY (sliced)` | 0 | Static pass + slice succeeded with validated real presets + G-code readback confirms requested supports/settings + measured grams/time reported + no warnings + whole-job totals within budget + no safety gate |

A safety gate always prevents READY and adds a `gate` finding. Unreadable files exit 2 with an error message.

## Static checks (facts)

- **Mesh**: watertight, consistent winding, is_volume, body count (connected components; enclosed inward-facing shells are classified as sealed cavities, not floating bodies), floating components (bodies not touching the lowest Z plane; tolerance 0.05 mm), units plausibility (largest extent <2 mm or >1000 mm), triangle/solid counts. STEP/3MF/OBJ/PLY are normalized to mm on load (3MF `unit` attribute applied; OBJ UV/normal seams merged) and downstream lint/slicing uses that same normalized geometry.
- **Bed**: extents vs brief/config bed; fits current / fits after 90° Z rotation; seated at Z=0 (|z_min| ≤ 0.05 mm); bed contact area of downward faces near Z=0; contact <20 mm² → brim/orientation warning; 0 → error.
- **Overhang / bridges**: downward faces (excluding bed footprint) whose angle from vertical exceeds the limit + 0.5° tolerance (default material `max_overhang_deg`, or calibrated `calibration_overrides.max_overhang_deg`). Horizontal downward clusters supported by vertical walls on two opposing sides are classified as **bridges** with a span; short bridges within the guideline (~20 mm) are excluded from support-required area and only longer spans warn. Remaining (one-sided/unupported) overhangs report area, projected area, worst angle, top 8 spots, estimated support volume (~12% dense support under projected overhang from bed).
- **Thin walls**: inward ray cast (rtree) from up to 1500 near-vertical faces, largest faces sampled first plus a stride; starts 0.001 mm inside the surface so ultra-thin walls are still hit; measures thickness perpendicular to walls; compares min/p5 and area-weighted thin fraction against the use-case wall floor (max(use-case min, nozzle)). Thin fraction/area >2% → error; 0–2% → warning; below one nozzle line on >1% → error. A failed ray-cast emits `WALL-003` warning (CAUTION), never a silent pass. Horizontal thin layers and unsampled spots can still be missed.
- **Orientation candidates**: 24 axis-aligned rotations scored to minimise overhang, maximise bed contact, minimise height; top 4 with xyz Euler angles. Heuristic: ignores bridging, finish, seams, strength; only axis-aligned.

## Use-case / material rules

- Material recommendation from preset order if brief has none (marked auto-selected); non-preferred material → warning.
- UV check for `outdoor`; heat check against `max_service_temp_c` or an assumed 65 °C minimum for `hot`/`dishwasher` (error above heat deflection, warning within 10 °C); `wet` PLA warning; `chemical` PLA/ABS warning; high-impact preset + low-impact material → warning.
- Load: `load_direction == z` → warning (cross-layer weakness); unknown → note + coupon.
- Fit clearances: `brief.clearances` entries `{name, kind, measured_mm}` compared against heuristic per-side ranges (press 0–0.05, snug 0.05–0.15, removable 0.15–0.30, sliding 0.20–0.40, rotating 0.25–0.50 mm) or calibrated `clearance_mm[kind] ±0.05`. Below → error; above → warning; declared fit without measured value → warning + coupon.
- Bodies: `brief.bodies` declared and different from measured → error; multiple bodies undeclared → warning; intentional print-in-place should declare `bodies`.
- Safety gate as above.

## printlint cross-check

`printlint check` (MIT, pinned v0.7.0) runs with mapped printer/material profiles, nozzle, layer height and bed (non-STL inputs are linted from the normalized STL). Its failed findings are merged, de-duplicated only against the exact equivalent 3dps finding (e.g. P001 vs `MESH-001`, P005 vs `SUP-*` or a calibrated overhang limit). Profile limits: printlint natively models PLA/PETG/ABS/ASA/TPU; PA/PC fall back to PETG/ABS profiles with a note. Unsupported printer names use `generic` + explicit bed (Ender-3/Voron names map to their profiles). A printlint execution error is reported as `LINT-ERR` warning (CAUTION), never hidden; missing printlint is recorded as unavailable.

## Sliced verification

- Backend auto-detected from config or `--slicer`; the report includes `backend` and `backend_source` (`explicit` / `config` / `auto-detected`). Before slicing, presets are validated against the brief: printer model, nozzle, machine/process `compatible_printers`, filament `filament_type` (support materials excluded), and material compatibility. If a preset cannot match (e.g. brief requests a different printer or unknown nozzle), slicing is skipped (`slice_attempt.available=false`) and the verdict stays static — never READY for a substituted machine. Wrong backend name/config is also static-unavailable, not FAIL.
- Supports enabled only when brief allows and non-bridge overhang area >1 mm²; Bambu/Orca process JSON sets `support_threshold_angle` from the overhang limit and `curr_bed_type` from config (default `Textured PEI Plate`). Layer height overrides the nearest compatible process profile; perimeters/infill come from the use-case preset (min perimeters for `material`/`time` priorities).
- Every slice runs in a fresh staging directory after removing known generated outputs; stale G-code/3MF can never be reported as a new success. Bambu/Orca CLI → `result.json` + G-code header + config block; PrusaSlicer → comment/config block parsed across the file (not just the first lines). Effective G-code settings (supports, perimeters, infill, layer height) are validated against what was requested: support mismatch fails (`SLICE-001`); other mismatches warn; missing readback warns. Measured grams/time override heuristic in the report and budget checks.
- Slicer warnings → `SLICE-002` warning; failure → `SLICE-001` error; missing grams/time → `SLICE-003` warning. Report includes `profiles_used`, `requested_settings`, `effective_settings`, bed type and whole-job totals. If no slicer is available or config incompatible, report says slice skipped; verdict stays `PASS (static)` or lower.

## Material-saving report

- Heuristic: shell (area × wall thickness × 0.9, capped at volume) + infill% × remaining volume; density × volume; support volume from non-bridge overhang; purge 0 for single material; coupon cost from the actual generated coupon geometry with supports excluded (or sliced coupon when slicing is available). Effective throughput 5 mm³/s for time. Typically ±20–30% vs slice. Whole-job total = per-unit × quantity + coupon.
- Sliced totals: report keeps per-copy grams/time (`total_g`, `time_min`) and adds `per_copy_*`, `job_total_g`, `job_time_min` = per-copy × quantity + coupon. Budgets are always checked on whole-job totals: sliced over → error; heuristic over → warning; sliced missing grams/time → warning, never treated as within budget. Cost requires `material_cost_per_g` (brief) or config `defaults.price_per_g`; without a price `BUD-003` warning caps at CAUTION.
- Savings tips are generated from actual facts and stay at/above floors: support cost and an orientation candidate that reduces overhang, walls above minimum when priority is material/time, material mismatch. Infill is never suggested below the preset floor.

## Limits — be honest

- Geometry checks are heuristics, not simulations. No FEA, no fatigue, no thermal/chemical testing, no certified food/child/medical/electrical safety.
- Bridge classification uses face adjacency and opposing supporting walls; actual bridge tolerance depends on material/cooling/geometry. Thin-wall sampling can miss local thin spots; orientation search is axis-aligned only. Calibration `shrinkage_pct` is recorded but not auto-applied; flow multiplier is applied to the slicer flow ratio.
- Static PASS never proves fit or strength. READY adds a real slice with local presets, but still no physical proof. A test coupon / physical load test may be required.
- Preview SVG is a lightweight orthographic aid with overhang faces highlighted red and problem spots orange; never judge printability from the picture alone.
