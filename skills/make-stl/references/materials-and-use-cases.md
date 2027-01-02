# Materials and use-case presets

The source of truth is `3dps presets --json` (data in the `3dps` package: `materials.json` and `use_cases.json`); the tables below are a quick orientation snapshot and must not override that output. Values are typical desktop-FDM heuristics with confidence labels, not certified engineering data. Prefer the filament datasheet and the user's calibration. Treat safety-gate CAUTION as a ceiling, not a passing grade: the workflow cannot certify food/child/medical/electrical/pressure/overhead/safety-critical use.

## Use-case presets

| Preset | Aliases | Materials (preferred order) | Min wall | Perims (min/rec) | Infill | Supports | Orientation | Impact | Safety gate |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `decorative` | ornament, display | PLA, PETG | 0.8 mm | 2/2 | 10% | conditional | cosmetic | low | no |
| `household` | home | PETG, PLA, ASA | 1.2 mm | 2/3 | 15% | conditional | balanced | medium | no |
| `dirty-workshop` | dirty, workshop, rough, abusive | PETG, ASA, PA, ABS | 1.6 mm | 3/4 | 25% | avoid | strength | high | no |
| `outdoor` | outside, garden | ASA, PETG, PA | 1.6 mm | 3/3 | 20% | avoid | strength | medium | no |
| `mechanical-load` | mechanical, load, structural | PETG, PA, ASA, PC | 1.8 mm | 4/4 | 30% | avoid | strength | high | no |
| `flexible` | flex, tpu | TPU | 0.8 mm | 2/2 | 15% | conditional | balanced | high | no |
| `food-contact` | food, kitchen | PETG, PLA, TPU | 1.2 mm | 3/3 | 20% | avoid | balanced | medium | **yes** |
| `child-toy` | toy, kids | PETG, TPU | 1.6 mm | 3/3 | 20% | avoid | strength | high | **yes** |

`supports_policy`: `avoid` = supports not allowed by default (redesign); `conditional` = supports only if geometry demands and the user confirms. Supports enabled in a brief still produce a `SUP-001` warning after slicing, so supported prints stay `CAUTION — TEST FIRST` unless supports are removed. `safety_gate` = verdict capped at CAUTION and never certified.

**"Dirty"** means rough, abusive or grimy use (workshop jigs, garage/outdoor fixtures, repeatedly knocked/handled parts): sturdiness wins over material shaving — impact-tolerant material, ≥1.6 mm walls / 3–4 perimeters, ≥25% infill, load/impact along layers, avoid thin protrusions, chamfer edges. If the part must also be cleaned/washed, add that to `brief.assumptions`; material choice may need to change (e.g. dishwasher heat limits).

## Material properties (typical)

| Key | Density g/cm³ | Heat deflection | UV | Toughness / impact | Enclosure | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| `pla` | 1.24 | ~55 °C (50–60) | low | low / brittle | not required | Easiest; stiff, accurate; softens in heat/sun, degrades outdoors; poor for rough use |
| `petg` | 1.27 | ~70 °C (65–80) | medium | high / med-high | not required | Tough, good layer adhesion, chemically decent; stringy; default sturdy household/workshop choice |
| `abs` | 1.04 | ~85 °C (85–100) | low-med | med-high / med-high | recommended | Heat/impact; warps, fumes, yellows outdoors (ASA better) |
| `asa` | 1.07 | ~90 °C (90–105) | high | med-high / med-high | recommended | Outdoor/UV + heat; ABS-like printing needs |
| `tpu` | 1.21 | ~65 °C (60–75) | medium | high / high, flexible | not required | Gaskets, grips, bumpers; slow, direct-drive tuning |
| `pa` (nylon) | 1.14 | ~100 °C (90–120) | medium | high / high | recommended | Strong/tough/heat; hygroscopic (dry), warps; advisory in v1 |
| `pc` | 1.20 | ~115 °C (110–130) | med-low | high / high, stiff | required | Very tough/heat-resistant; high temps, warps, chamber; advisory in v1 |

Environment heuristics used by verify:
- `outdoor` (or preset `requires_uv_resistance`): PLA and ABS → error, PC → warning; ASA is the best common choice, PETG tolerable for milder exposure.
- `max_service_temp_c`: above the material's typical heat deflection → error; within 10 °C → warning + test coupon.
- High-impact use case + brittle material (PLA) → warning; prefer PETG/ASA.
- Load declared along Z or with unknown direction → warning, test coupon recommended; `mechanical-load` without a declared load → warning.
- No material in the brief: the workshop default if it suits the use case and environment, otherwise the first preferred material that does, with a warning.

## Safety gates

`food-contact`, `child-toy`, and safety categories `food`, `child`, `medical`, `mains`, `pressure`, `overhead`, `safety-critical` activate the gate:
- food: FDM layer porosity harbours bacteria; most filaments/additives aren't food-certified → certified material/coating or other process needed; not certified.
- child: not toy-safe certified (EN 71 / ASTM F963); check small detachable parts and sharp points.
- medical/mains/pressure/overhead/safety-critical: independent engineering and physical testing required; geometry checks cannot certify.
The report can still measure/fix geometry, but it caps the verdict at **CAUTION — TEST FIRST** and never issues READY.

## Material saving rules

- Use the use-case **strength floor** (min wall/perimeters/infill) as a hard lower bound; saving never undercuts it silently. Printing with the minimum perimeters can leave a solid shell thinner than the wall minimum (household: 2 × 0.42 = 0.84 mm against 1.2 mm), so treat it as a real loss of strength and test loaded parts.
- `strength`: `light` (2 walls, 10% infill), `normal` (3, 15%) or `strong` (4, 30%) is the user's own choice and replaces the walls and infill of the preset. Below the preset it warns with `STR-001`. `3dps strength` slices all three for comparison. Never choose a lower one for the user.
- `efficiency_priority`: `material` or `time` → use `min_perimeters` instead of `recommended_perimeters` and surface floor-preserving savings; `strength_per_gram`/`balanced` → keep recommended walls. Infill is never suggested below the preset floor.
- Savings levers: orientation/support elimination (largest wins), chamfers/teardrops instead of supports, shell+infill not solid, hollow/trays, split parts, test coupon instead of full reprint.
- Budgets: `max_material_g`, `max_time_min`, `max_cost` in the brief. Sliced checks use whole-job totals (per-copy × quantity + coupon) and fail the budget when exceeded or when the slicer failed to report measured grams/time; heuristic estimates warn (slice to confirm). `max_cost` requires `material_cost_per_g` (or config `defaults.price_per_g`); without a price it is a warning (CAUTION), not a pass.
- `coupon_requested`: when slicing is available the actual coupon STL is sliced without supports and its measured grams/time are added to job totals; otherwise the heuristic estimate is computed on the real coupon geometry (no support material, since coupons print without supports). It counts toward the budget trade-off.
