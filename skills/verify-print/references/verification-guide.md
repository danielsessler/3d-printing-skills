# Verification guide

`3dps verify <file> [--brief brief.json]` combines deterministic geometric facts, use-case/material rules, a printlint cross-check, optional lightweight previews, and optional headless slicing.

## Verdicts and exit codes

| Verdict | Exit | Rule |
| --- | --- | --- |
| `FAIL` | 2 | Any error finding: unreadable/broken mesh, bad winding/non-volume, bed overflow (not fixable by 90° rotation), floating components, body count mismatch, no bed contact, supports required but refused (`supports_allowed: false`), walls below the nozzle on >1% of sampled wall area/samples or below the use-case floor on >2%, fit too tight, slice failed, budget exceeded (sliced) |
| `NEEDS SUPPORTS` | 3 | No errors, but supports are required and `supports_allowed` is `null`. Outranks every warning; slicing is skipped |
| `CAUTION — TEST FIRST` | 1 | No errors, but warnings: supports approved but not sliced yet, long bridges, marginal walls, material not ideal, load along Z, service temp near limit, uncalibrated/declared fits, slicer warnings, heuristic/unverified budget overrun, slicer not reporting grams/time, failed thin-wall check, printlint error, safety gate (a ceiling, never a passing grade) |
| `PASS (static)` | 0 | No errors/warnings, slicing not done (no slicer / `--no-slice`) or slice unavailable because presets/config failed validation. Does **not** mean "will print": fit/strength/time not verified |
| `READY (sliced)` | 0 | Static pass + slice succeeded with validated real presets + G-code readback confirms requested supports/settings + measured grams/time reported + no warnings + whole-job totals within budget + no safety gate |

A safety gate always prevents READY and adds a `gate` finding. Unreadable files exit 2 with an error message.

## Static checks (facts)

- **Mesh**: watertight, consistent winding, is_volume, body count (connected components; enclosed inward-facing shells are classified as sealed cavities, not floating bodies), floating components (bodies not touching the lowest Z plane; tolerance 0.05 mm), units plausibility (largest extent <2 mm or >1000 mm; unitless files under 10 mm need a confirmed size, `SIZE-002`; `brief.size_mm` is compared in any orientation within 0.5 mm or 1%, `SIZE-001`), triangle/solid counts. STEP/3MF/OBJ/PLY are normalized to mm on load (3MF `unit` attribute applied; OBJ UV/normal seams merged) and downstream lint/slicing uses that same normalized geometry.
- **Bed**: extents vs brief/config bed; fits current / fits after 90° Z rotation; seated at Z=0 (|z_min| ≤ 0.05 mm); bed contact area of downward faces near Z=0; contact <20 mm² → brim/orientation warning; 0 → error. For large parts, the outline must also fit clear of the machine preset's blocked area with 2.5 mm to spare, as is or turned 90° (`BED-006`).
- **Overhang / bridges**: downward faces (excluding bed footprint) whose angle from vertical exceeds the limit + 0.5° tolerance (default material `max_overhang_deg`, or calibrated `calibration_overrides.max_overhang_deg`). A flat ceiling is a **bridge** when lines through at least 95% of its sampled points end on supporting walls at both ends; the span is the longest such crossing. Caps around a post and shelves with a free edge are cantilevers; short bridges within the guideline (~20 mm) are excluded from support-required area and only longer spans warn. Remaining (one-sided/unupported) overhangs report area, projected area, worst angle, top 8 spots, estimated support volume (~12% dense support under projected overhang from bed).
- **Loading**: zero-area triangles from CAD export are removed (points within 0.0001 mm merged), only when that alone gives a closed solid. Real holes and flipped faces are still reported.
- **Thin floors**: the same ray cast through flat faces, counted only where the opposite face is flat too and at least 20 mm² is thin.
- **Thin walls**: inward ray cast (manifold3d; a slower fallback with fewer samples for broken meshes) from up to 1500 near-vertical faces, largest faces sampled first plus a stride; starts 0.001 mm inside the surface so ultra-thin walls are still hit; measures thickness perpendicular to walls; compares min/p5 and area-weighted thin fraction against the use-case wall floor (max(use-case min, nozzle)). Thin fraction/area >2% → error; 0–2% → warning; below one nozzle line on >1% → error. A failed ray-cast emits `WALL-003` warning (CAUTION), never a silent pass. Horizontal thin layers and unsampled spots can still be missed.
- **Orientation candidates**: 24 axis-aligned rotations scored to minimise overhang, maximise bed contact, minimise height; top 4 with xyz Euler angles. Heuristic: ignores bridging, finish, seams, strength; only axis-aligned.

## Use-case / material rules

- Material recommendation from preset order if brief has none (marked auto-selected); non-preferred material → warning.
- UV check for `outdoor` (PLA/ABS error, PC warning); heat check against `max_service_temp_c` or an assumed 65 °C minimum for `hot`/`dishwasher` (error above heat deflection, warning within 10 °C); `wet` PLA warning; `chemical` PLA/ABS warning; high-impact preset + low-impact material → warning.
- Material omitted: workshop default if it suits the part, otherwise the recommendation plus `MAT-008` warning.
- Load: `load_direction == z` → `LOAD-001` warning (cross-layer weakness); unknown → `LOAD-002` warning + coupon; `mechanical-load` with load `none` → `LOAD-003` warning.
- `moving_parts` without a sliding/rotating clearance → `MOVE-001` warning. `cosmetic_priority: high` with supports → `COS-001` warning.
- Fit clearances: `brief.clearances` entries `{name, kind, designed_mm, measured_mm}` (modelled gap, caliper reading) compared against heuristic per-side ranges (press −0.10–0.05, snug 0.05–0.15, removable 0.15–0.30, sliding 0.20–0.40, rotating 0.25–0.50, loose 0.40–10 mm; only press may overlap, and loose never asks for calibration) or calibrated `clearance_mm[kind] ±0.05`. Below → error; above → warning; no value → warning + coupon. A designed gap in range still warns until calibrated; designed plus measured in range counts as confirmed.
- Bodies: `brief.bodies` declared and different from measured → error; multiple bodies undeclared → warning; intentional print-in-place should declare `bodies`.
- Safety gate as above.

## printlint cross-check

`printlint check` (MIT, pinned v0.7.0) runs with mapped printer/material profiles, nozzle, layer height and bed (non-STL inputs are linted from the normalized STL). Its failed findings are merged, de-duplicated only against the exact equivalent 3dps finding (e.g. P001 vs `MESH-001`, P005 vs `SUP-*` or a calibrated overhang limit). Profile limits: printlint natively models PLA/PETG/ABS/ASA/TPU; PA/PC fall back to PETG/ABS profiles with a note. Unsupported printer names use `generic` + explicit bed (Ender-3/Voron names map to their profiles). When the part needs supports and the brief does not refuse them, printlint runs with `--supports`, so its overhang/island findings (P005/P007) become warnings. A printlint execution error is reported as `LINT-ERR` warning (CAUTION), never hidden; missing printlint is recorded as unavailable.

## Sliced verification

- Backend auto-detected from config or `--slicer`; the report includes `backend` and `backend_source` (`explicit` / `config` / `auto-detected`). Before slicing, presets are validated against the brief: printer model, nozzle, machine/process `compatible_printers`, filament `filament_type` (support materials excluded), and material compatibility. If a preset cannot match (e.g. brief requests a different printer or unknown nozzle), slicing is skipped (`slice_attempt.available=false`) and the verdict stays static — never READY for a substituted machine. Wrong backend name/config is also static-unavailable, not FAIL.
- Supports enabled only when brief allows and non-bridge overhang area >1 mm²; Bambu/Orca process JSON sets `support_threshold_angle` from the overhang limit and `curr_bed_type` from config (default `Textured PEI Plate`). Layer height overrides the nearest compatible process profile; perimeters/infill come from the use-case preset (min perimeters for `material`/`time` priorities).
- Every slice runs in a fresh staging directory after removing known generated outputs; stale G-code/3MF can never be reported as a new success. Bambu/Orca CLI → `result.json` + G-code header + config block; PrusaSlicer → comment/config block parsed across the file (not just the first lines). Effective G-code settings (supports, perimeters, infill, layer height) are validated against what was requested: support mismatch fails (`SLICE-001`); other mismatches warn; missing readback warns. Measured grams/time override heuristic in the report and budget checks.
- Slicer warnings → `SLICE-002` warning; failure → `SLICE-001` error; missing grams/time → `SLICE-003` warning. Report includes `profiles_used`, `requested_settings`, `effective_settings`, bed type and whole-job totals. If no slicer is available or config incompatible, report says slice skipped; verdict stays `PASS (static)` or lower.

## Material-saving report

- Several files in one `verify` are pieces of one job: each is checked without budgets, then the totals (sliced only if all were sliced) are compared with the shared budget. The coupon is counted once.
- Heuristic: shell (area × wall thickness × 0.9, capped at volume) + infill% × remaining volume; density × volume; support volume from non-bridge overhang; purge 0 for single material; coupon cost from the actual generated coupon geometry with supports excluded (or sliced coupon when slicing is available). Weight is typically within ±30% of a slice. Time = layers × the longer of the material's minimum layer time and plastic per layer ÷ flow; it was fitted to 68 Bambu Studio slices with a 0.4 mm nozzle (0.6–1.3× the sliced time) and is too short for slower printers and finer nozzles. Whole-job total = per-unit × quantity + coupon.
- Sliced totals: report keeps per-copy grams/time (`total_g`, `time_min`) and adds `per_copy_*`, `job_total_g`, `job_time_min` = per-copy × quantity + coupon. Budgets are always checked on whole-job totals: sliced over → error; heuristic over → warning; sliced missing grams/time → warning, never treated as within budget. Cost requires `material_cost_per_g` (brief) or config `defaults.price_per_g`; without a price `BUD-003` warning caps at CAUTION.
- Savings tips are generated from actual facts and stay at/above floors: support cost and an orientation candidate that reduces overhang, walls above minimum when priority is material/time, material mismatch. Infill is never suggested below the preset floor.
- When `brief.minimize_material` is true, the report records `minimize_material` and `cutout_shape` and suggests symmetric geometric cut-outs for wide, thin sections (`lighten` keeps the solid part below 10% estimated saving) with `3dps lighten ... --brief ... --shape <shape>` (Z vertical holes, solid border/struts, target ~20–25% and hard cap ~30–35%; sturdier bias). Slicers have no Voronoi infill pattern; gyroid remains the closest isotropic sparse infill. Verify baseline and lightened STLs and keep the lightened one only if material/time improves without lowering the verdict. For large reductions, `--style skeleton` opens all cells into an organic rib network (defaults ~50% target, 65% cap, thicker struts); this is heuristic topology-lightweighting, not FEA topology optimization.

## Changes between runs

- `report.json` keeps a snapshot of the last run and of the first run with a valid solid. Each verify compares against both, **per copy**, so changing the quantity is not a saving.
- Sliced grams are compared only with sliced, estimated only with estimated. When only one of the two runs was sliced, the comparison uses both estimates and says so. Open meshes have no usable volume and are never counted.
- Changed settings (material, layer height, walls, …) are listed beside the difference. An issue that is "no longer reported" may be gone because the brief changed, not the geometry.
- Deleting `3dps-output/` or moving the model starts the history again.

- `changes.jpg`/`.svg` show up to five steps: the first version and the latest four. Each step is drawn from above and below on the front and on the opposite side. A step is added when the shape or its estimated weight changes; checking the same version again only refreshes its numbers. The SVG holds the same images with sharp text.
- Blue marks triangles whose centre is not on the previous version's surface, after lining both versions up. Small changes inside one large flat face, such as a filled hole, may stay grey, and a rotated part turns mostly blue. Red also includes short bridges that need no support. Parts above 30,000 triangles after simplification are not drawn.

## Hollowing suggestion

- Fills the solid with a voxel grid (about 90 cells on the longest side, at least 0.5 mm) and finds regions deeper than the printed wall plus one cell.
- Net saving = infill removed − new walls around the cavity. Reported only from 0.5 g and 5% of the part. It is an estimate for a cavity that follows the shape; a simple pocket saves somewhat less.
- Parts with a sealed cavity are skipped. Strength, screws and access are not evaluated, so it always needs the user.
- Features without a purpose are not detected by the tool; the agent reviews them against the brief.

## Split suggestion

- Runs when a valid solid has at least 20 mm² of unsupported overhang or over-long bridges, or does not fit the bed. Skipped above 100,000 triangles.
- Cuts the mesh at the largest flat levels and the middle of each axis, then finds the best orientation of every piece. Suggested only if one cut gives 2–4 pieces, a joint of at least 25 mm², and at most half the problem area of the best single-piece orientation.
- Only one flat, axis-aligned cut is tested. Joint strength, looks and tool access are not. The grams saved are estimated support material only, without pins, screws or glue.

## Limits — be honest

- Geometry checks are heuristics, not simulations. No FEA, no fatigue, no thermal/chemical testing, no certified food/child/medical/electrical safety.
- Bridge classification samples points and straight lines; actual bridge tolerance depends on material/cooling/geometry. Thin-wall sampling can miss local thin spots; orientation search is axis-aligned only. Calibration `shrinkage_pct` is recorded but not auto-applied; flow multiplier is applied to the slicer flow ratio.
- Static PASS never proves fit or strength. READY adds a real slice with local presets, but still no physical proof. A test coupon / physical load test may be required.
- Preview SVG (`--preview`) is a lightweight orthographic aid with overhang faces highlighted red and problem spots orange; never judge printability from the picture alone.
