---
name: verify-print
description: Check an STL, 3MF, OBJ or STEP model before printing — mesh validity, overhangs/supports, thin walls, bed fit/contact, fits, use-case and material suitability, safety gates, material-saving report, and optional headless slicing (Bambu Studio, OrcaSlicer, PrusaSlicer) for a slice-verified READY verdict. Use when the user asks "will this print?", to review a model before printing, or after any model change.
license: MIT
---

# Verify a print

Give an honest, use-case-aware answer to **"will this print?"** — without claiming geometry checks prove success or safety. Works standalone on existing STL/3MF/OBJ/PLY/STEP files and is the required gate for `make-stl`.

Verification itself does not edit a model. If the user asks for a redesign, a revision or a new part (rather than verifying what exists), hand off to `make-stl` and follow its table: new designs start with ideas to pick from and need a draft approved, small changes need one approval. Choosing a suggested improvement during verification follows the improvement rules below.

## Preconditions

Use the shared venv/CLI created by `setup-3d-printing` (default `~/.local/share/3d-printing-skills/venv`, or `$THREEDPS_VENV`):

```bash
<venv>/bin/3dps doctor --require 0.8.0
```

If `doctor` rejects `--require` or reports `engine_version` as too old, the engine is older than this skill: re-run `setup-3d-printing`'s `scripts/setup.py` before continuing.

- If the environment is missing → run `setup-3d-printing`. `doctor` reports `ok` (static engine usable) separately from `sliced_ready` (slicer + workshop configured).
- If no slicer is configured → you can still verify statically (best verdict `PASS (static)`); `READY (sliced)` needs an installed slicer + validated presets. Never install another slicer automatically; ask first, and only install OrcaSlicer if no slicer exists and the user has no preference.
- Static verification works without configuring a slicer; do not block baseline checks on setup of sliced verification unless the user wants READY.

## 1. Brief (use case first!)

If a `brief.json` beside the model or in `<file-dir>/3dps-output/<stem>/` exists, **verify that it is the current brief for this part** before reusing it (the CLI discovers and uses it automatically when `--brief` is omitted; it never overwrites an existing saved brief). If flags like `--use-case/--material/--printer` override a saved brief, report the effective values; the saved file is left untouched. Otherwise create a brief with defaults and explicit assumptions, asking the user **at most 3 blocking questions** (with recommended answers):

- Use case: `decorative`, `household`, `dirty-workshop` (rough/abusive/grime → sturdy rules), `outdoor`, `mechanical-load`, `flexible`, `food-contact`, `child-toy`. (Aliases accepted.)
  An everyday indoor holder, hook or organizer is `household`, also when it hangs on a wall and holds something light, up to about a kilogram. `mechanical-load` is for parts that carry several kilograms or work against force.
- Environment / max temperature; load type and direction (`xy`/`z`).
- Printer/nozzle/material (if omitted: the workshop default when it suits the part, otherwise the recommendation plus a `MAT-008` warning to resolve with the user), supports allowed? (`null` until the user decides; avoid them), dimensions/fits/moving parts, quantity, material/time budget, safety category.

Don't assume a joint's purpose or a material's fitness silently. Unknown or misspelled brief fields are rejected with a suggestion, because a dropped field could hide a safety gate or budget; fix the name, never delete the field to get past it. Strings like `"false"` are parsed as booleans; invalid types/NaN/empty non-object briefs are rejected with exit 2 before creating job artifacts. See `3dps presets --json` for the exact use-case and material tables.

## 2. Run verification

```bash
<venv>/bin/3dps verify <file> [<file> ...] [--brief brief.json] [--out DIR] [--slicer <backend>]
```

Useful flags: `--no-slice` (static only), `--preview` (also write `preview.svg`), `--use-case`, `--material`, `--printer`, `--strength`, `--json`, `--timeout`.

- Pass **all pieces of a split part in one command**. Each gets its own report without the budget, and `All pieces together` checks the budget against their sum (sliced only if every piece was sliced); relay both. Name a piece twice when it is printed twice.
- The terminal summary is the report: verdict, material, what changed since the last and first run, and what can be improved. Relay it in chat. **Do not write extra report, summary or notes files.**
- Everything generated goes to `<file-dir>/3dps-output/<stem>/`, which ignores itself in git: one `report.json` and one picture `changes.jpg`/`.svg` (both overwritten each run), a small `history.npz` behind the picture, and, when sliced, `ready.3mf` + G-code. Avoid `--out`; a custom folder is not git-ignored. The input is never modified. If older `*.verify/` folders are present, tell the user they can be deleted, but do not delete them unasked.
- Models other than STL use a folder with their suffix, such as `3dps-output/part.step/`.
- Re-running verify removes stale generated slice artifacts first, also when the new run does not slice, and slices in a fresh staging directory, so an old G-code file can never satisfy a new run.
- **Units**: STL, OBJ and PLY files carry none. The summary states the size it assumed; compare it with what the user expects and ask when it is not obvious. `SIZE-002` (under 10 mm) always needs that confirmation. Record the answer in `brief.size_mm`; never rescale on your own.
- **No printer known** → the slice is skipped with "No printer is set". Ask which printer to use; do not pick one.
- **Exit codes**: `0` READY/PASS, `1` CAUTION, `2` FAIL (or unreadable input), `3` NEEDS SUPPORTS. Use them for gating. **Read the summary even when the exit code is not 0**; open `report.json` only for detail such as problem coordinates; a traceback-free exit 2 from bad input/brief creates no report.
- `--json` prints the full report object (brief, verdict, findings, metrics, lint, slice, material report, coupon, calibration). `slice` includes `profiles_used`, `effective_settings` read back from G-code, requested settings, bed type and whole-job totals.
- Less common input formats (STEP, 3MF with units, OBJ with UV seams, PLY) are normalized to mm and sliced/linted from the exact measured geometry; inch 3MF is converted (not read as mm).

### When supports are needed

Supports are **avoided by default**. If non-bridge overhangs exceed the limit:
- **Not decided** (`supports_allowed: null`, the default) → **NEEDS SUPPORTS**, not sliced. The part is not broken, but it is not finished either. Show where it overhangs, offer a redesign, another orientation or a split first, then supports with their estimated grams, and ask. Record the answer.
- **Refused** (`false`, only when the user said so) → **FAIL**. Do not push supports again; present redesign options.
- **Approved** (`true`) → the slice enables supports (with the support threshold set from the overhang limit) and counts their material and time. Until it is sliced, `SUP-001` keeps the verdict at CAUTION. After a clean slice it is a note, and the part can be **READY**; tell the user what the supports cost and where they leave marks. With `cosmetic_priority: high`, `COS-001` still warns.
- Bodies that do not touch the bed (`MESH-003`) fail in every case: that is usually a modelling mistake.
- True bridges (every part of the ceiling lies between two supporting walls; a cap around a post does not) are classified separately from cantilevers; short bridges within the guideline are reported without failing; bridges longer than the threshold warn (`SUP-003`). Cantilevered ceilings still require support.
Never enable supports without the user's confirmation (`brief.supports_allowed = true`).

### Slicer backends

`--slicer auto` uses the configured backend; or pass `bambu-studio`, `orcaslicer`, `prusaslicer`. Detection and preset selection are generic (from setup); different backends are supported behind one adapter.

- Presets are **validated** before slicing: printer model, nozzle, machine/process compatibility and filament type must match the brief. A mismatch (e.g. brief asks for a different printer than configured, or a PA preset resolves to a support filament) does **not** silently slice something else: the slice is skipped with `slice_attempt.available=false` and the report explains why, staying at static verdict. The report never claims READY for a different printer/material than requested.
- Bambu Studio/OrcaSlicer use the configured bed type (default `Textured PEI Plate`); layer height overrides the nearest compatible process profile; supports readback must match the requested on/off consent or the slice fails.
- PrusaSlicer v1 requires explicit absolute `.ini` paths; missing presets, material mismatch, or an effective G-code config block that contradicts requested supports/infill/perimeters/layer height causes the slice to be unavailable/failed rather than a false READY.
- Slicing is local only — never send a job to a printer.
- `slice.backend_source` / `slice_attempt.backend_source` says why a backend was used: `explicit` (`--slicer`/brief), `config` (saved workshop config), or `auto-detected` (first detected: Bambu → Orca → Prusa). If the backend is not what the user expects, check `3dps setup detect`; switch with `3dps setup configure --backend <bambu-studio|orcaslicer|prusaslicer|auto>` or pass `--slicer` for one run. Linux AppImage/Flatpak OrcaSlicer installs are detected automatically (AppImage must be executable).

### Do the parts fit together?

Ask for, or export, **every part in its assembled position**, one file each; the file name is the part's name. Name the joint's two parts and the axis along which they go together in `clearances[]`, then:

```bash
<venv>/bin/3dps fit box.stl lid.stl --brief brief.json --slide lid=z:20     # quick, exit code 0/1/2
<venv>/bin/3dps verify box_print.stl lid_print.stl --brief brief.json --assembled box.stl lid.stl --slide lid=z:20
```

```json
{"name": "lid", "kind": "removable", "designed_mm": 0.25, "between": ["lid", "box"], "axis": "z"}
```

- The gap is measured on the sides of the joint; a lid that rests on its rim is not a zero gap. Opposite sides are averaged, so a part drawn off-centre still gives its clearance, and the tightest pair counts.
- `ASM-…-GAP`: the model differs from the declared gap by more than 0.05 mm. `ASM-HIT`: two parts are in the same place. `ASM-MOVE`: a part hits something on its way. `ASM-…-FAR` and `ASM-…-PART`: nothing was measured, so fix the position or the name.
- `--slide part=axis:mm` and `--turn part=axis:degrees@x,y,z` try a movement from the assembled position. Use them for everything that has to come off, go in or open.
- Never decide what a joint is for: the same 0.15 mm is right for a snug lid and wrong for a hinge. List undeclared close parts to the user and ask.
- Files that are not in assembled position cannot be measured. Say so instead of guessing.

### Strength is the user's choice

The use case suggests walls and infill; the user may choose `light`, `normal` or `strong` instead (`strength` in the brief). To let them choose with real numbers, slice all three and show the table:

```bash
<venv>/bin/3dps strength <file> --brief brief.json
```

It writes no files. Offer it when the part is heavier or slower than the user expected, or when they call it overkill. A choice below the use-case preset gives the warning `STR-001`: mention it once with a simple load test, then respect it.

## 3. Understand the verdict

| Verdict | Meaning |
| --- | --- |
| **FAIL** | Something blocks a successful print/use: broken mesh/non-volume, too big, floating bodies, body-count mismatch, supports required but refused by the user, walls below floor (below nozzle on >1% of wall area/samples, or below use-case floor on >2%), fit too tight, slicing failed, budget exceeded (sliced). Fix first. |
| **NEEDS SUPPORTS** | Nothing is broken, but the part needs supports and the user has not decided about them. Not a pass: resolve it with a redesign, another orientation, a split or the user's consent. |
| **CAUTION — TEST FIRST** | Printable but uncertain or suboptimal: supports approved but not sliced yet, long bridges, marginal walls, material not ideal for use case, declared fits inside heuristic range but uncalibrated, slicer warnings, heuristic/unverified budget overrun, slicer not reporting grams/time, thin-wall check failed, printlint error, or **any safety gate**. Print a test coupon / verify physically. |
| **PASS (static)** | All static checks passed, no slicing done (no slicer/`--no-slice`, or slice unavailable due to config/preset mismatch). Never call this "will print" — fit/strength/time remain unverified. |
| **READY (sliced)** | Static checks passed + headless slice succeeded with validated real presets + G-code readback confirms requested supports/settings + measured grams/time reported + no warnings + whole-job totals within budget + no safety gate. Still not a guarantee of physical strength/fit. |

**Safety gate (ceiling, not a passing grade; always caps at CAUTION, never READY):** food contact, child toys, medical, mains electricity, pressure, overhead/public loads, safety-critical. Say clearly that FDM prints are not certified for these uses; recommend certified materials/processes or professional testing. Geometry checks may still be useful, but never certify safety. A CAUTION caused by a safety gate is not "mostly passed" — it is uncertifiable by this workflow.

### What is checked

- Mesh: readable, watertight, consistent winding, bodies count (vs declared `bodies`), floating components, plausible units, bed fit/rotation, seated at Z=0, bed contact area.
- Supports/overhangs: non-bridge overhang area beyond material/calibration limit (with 0.5° float tolerance so exact 45° chamfers pass), worst angle, estimated support footprint/grams; true bridges classified by opposing supports with span vs guideline; candidate orientations (deduplicated).
- **Hard to print** (`PRINT-001`): thin free-standing sticks that wobble, and layers with dozens of small islands that leave strings. The geometry is valid and the slicer does not complain, so say clearly that the print will probably fail or look bad, and offer a sturdier design.
- Floors and flat sections: thinner than the use-case wall minimum → `FLOOR-001` warning, below half of it → error. A thin floor can be fine when nothing loads it; ask the user rather than assuming.
- Bed areas the printer keeps clear, read from the configured machine preset (`BED-006`).
- Enclosure for large ABS/ASA/PA parts and all PC (`MAT-009`): ask the user, then save it with `3dps setup preferences --enclosure yes|no`.
- Walls: inward ray-cast wall thickness vs nozzle and use-case floor, sampled from largest faces first and weighted by face area; spots listed; failed measurement caps at CAUTION.
- Fits: without `--assembled` the tool trusts the declared gap, so measure it whenever you have all parts (see below). Declared clearances vs `press/snug/removable/sliding/rotating/loose` ranges or user calibration; `designed_mm` is the modelled gap and needs calibration to pass without a warning; adding a caliper `measured_mm` confirms the printed gap. Moving parts without a sliding/rotating clearance warn (`MOVE-001`).
- **Earlier prints** (`LEARN-…`): what the user's print log says about this material, nozzle and printer. A problem that is still open warns when this part asks as much of the printer; a solved one is a note with the fix. Gaps that fitted well count as calibrated.
- Material/use case: material recommendation, UV/outdoor and hot/dishwasher service-temperature limits, wet/chemical notes, impact/brittleness for rough use, load-direction vs layer lines. Unknown load direction (`LOAD-002`), or `mechanical-load` with no load declared (`LOAD-003`), caps at CAUTION: ask the user, do not guess to clear it.
- **printlint** cross-check (MIT v0.7.0): independent evidence; extra findings are included, duplicates collapsed; a printlint execution error is reported (`LINT-ERR`) and caps at CAUTION rather than looking clean.
- **Material-saving pass**: heuristic grams (part + supports + purge + coupon) and time, plus **sliced measured** per-copy grams/time and whole-job totals (`per-copy × quantity + coupon`); budgets checked against the **same job scope** (`max_material_g`, `max_time_min`, `max_cost` with `material_cost_per_g` or config `defaults.price_per_g`). Unmeasured budgets or missing price are warnings (CAUTION), never silent passes. Savings tips never go below the use-case floors (e.g. no lowering infill below the preset floor). Present trade-offs, never silently weaken the part.
- **Minimum-material briefs** (`minimize_material: true`, `cutout_shape`: `organic`/`hexagon`/`circle`/`square`): cut-outs only save plastic on wide, thin sections, and `lighten` keeps the solid part when it estimates less than 10% saving. The report suggests symmetric cut-outs via `3dps lighten ... --brief <brief> --shape <shape>` (Z-axis support-free holes, solid border/struts, sturdy removal caps; no Voronoi slicer infill — gyroid stays the infill). When reviewing a lightened part, note whether the user compared it against the baseline; if not, ask for the baseline or verify it so the material saving is proven and the verdict did not drop. Patterns should be symmetric when the geometry allows. For large reductions, `--style skeleton` leaves an organic rib network (topology-optimised-bracket-like, heuristic not FEA); report the heavier verification caveat and recommend a physical load test.

**Show the user `changes.jpg`** after a run that changed the part or suggests a split: inline if your interface can display images, otherwise give the path. It shows the first and latest versions side by side at one scale, from above and below on both the front and the opposite side: blue = changed since the previous step, red = steep overhang, plus the suggested split pieces as printed. Look at it yourself too: a misplaced feature is obvious there. `--no-renders` skips it.

Pictures (`changes.jpg`; `--preview` also writes `preview.svg`, red overhang faces, orange problem spots) confirm the numbers; **numbers decide** — never conclude "looks fine" from an image.

## 4. Coupons and calibration

If the report recommends a test coupon or declared fits/strength/heat are uncertain:

```bash
<venv>/bin/3dps coupon   # writes ./3dps-output/coupon.stl
```

The coupon has a loose peg and seven sockets with known clearances: the user tries the peg and names the socket that feels right for each fit. Then record the result into user config so future reports improve:

```bash
<venv>/bin/3dps calibrate record --material petg --clearance-kind snug --clearance-mm 0.15
<venv>/bin/3dps calibrate record --material petg --max-overhang-deg 50 --shrinkage-pct 0.3
<venv>/bin/3dps calibrate show
```

Coupon material counts toward the budget trade-off; mention it. When slicing is available and `coupon_requested` is true, the generated coupon is sliced (no supports) so its measured grams/time join the job totals; otherwise a heuristic estimate of the actual coupon geometry is used. User calibration overrides defaults for clearance/overhang and flow (applied to slicer flow ratio); `shrinkage_pct` is recorded for reference only. Values apply only to the material and nozzle they were recorded for (default: the workshop's).

### Print log

When the user says how a print came out, log it; every later check with the same material and nozzle uses it:

```bash
<venv>/bin/3dps log add part.stl --result fail --problem stringing
<venv>/bin/3dps log add part.stl --result success --solved stringing --fix "dried the filament" --fit lid=good
<venv>/bin/3dps log show --material petg     # what worked, success rate, latest prints
<venv>/bin/3dps log remove 3                 # also forgets what was learned from it
```

Look there first when the user asks about a print problem. If a recorded fix matches, suggest that before anything else. Recommend one change at a time. A value from `calibrate record` goes before the log. The log is one file on this computer (`prints.json` in the data folder); tell the user so the first time.

## 5. Apply or offer improvements

`Can be improved (mode: …)` lists every open issue and saving. The mode is the user's setup choice; anything they say in this conversation overrides it. If it is not chosen, work as `ask`; offer `auto` (`3dps setup preferences --improvements ask|auto`) when the user keeps accepting everything.

- **ask**: show the numbered list with expected savings, let the user pick, then apply only those.
- **auto**: apply items tagged `auto` in the parametric source, re-export and re-verify, for at most 3 rounds. Support fixes are never `auto`, even when a redesign would solve them. Stop earlier if a round brings no gain. Then present items tagged `ask user`.
- Items tagged `ask user` need a decision in both modes: supports, material, fits, budgets, fewer walls, removing features, hollowing, splitting, and reorienting a loaded part.
- With only a mesh and no source, propose the fixes; do not edit the mesh to pass checks.

**Purpose review (every run).** The tool cannot know what a feature is for, so look for material without a job yourself. Go through the brief, the source if there is one, and `changes.jpg`, and name the purpose of each feature: carries load, locates or mates, fastens, gives clearance or access, stiffens, guides printing, or is wanted for looks. Typical candidates are leftover bosses or tabs, holes nothing uses, plates thicker than their load needs, oversized flanges, duplicate ribs, and solid corners far from any load.
- List what has no evident purpose as "possibly unnecessary", with its location and a rough saving if you can work one out. Say it is your judgement, not a measurement.
- Ask before removing anything, in both modes: the user may know a reason you cannot see. If they confirm a purpose, add it to `brief.assumptions` so it is not raised again.
- Skip the list when everything has a clear job. Do not invent candidates.

**Hollowing (`HOLLOW`)** appears when a cavity would use less plastic than the infill it replaces, after counting the extra walls. Give the location, the estimated saving and the cost: less stiffness, and possibly an open pocket that collects dirt. A thick part without this item is already cheap inside, so do not suggest hollowing it. Fasteners, inserts and load paths need solid material around them.

**Splitting (`SPLIT`)** appears when a test cut showed that separate pieces need clearly less support, sag less, or fit the bed. Give the user the cut position, the before/after support area, any grams saved, and the cost: assembly and a visible seam. Ask whether to **screw** (strong, can be reopened) or **glue** (simple, permanent). After approval, `make-stl` builds the pieces; verify them in one command and compare the combined grams with the original.

## 6. Report to the user

Keep it short, in chat:
1. Verdict, and the previous verdict if it changed.
2. **What improved**: grams, percent and time saved since the last and first run, and which issues went away. Use the tool's numbers and say whether they are sliced or estimated. If material went up, say so and why. If settings changed too, do not credit the whole difference to the design.
3. **What can still be improved**: fixes first, then savings with their trade-off, including possibly unnecessary features and hollowing.
4. Safety gate if active, what stays unverified (strength, fit), and what would raise the verdict.
5. The file to print. Mention other paths, presets or raw measurements only when they matter to a decision or the user asks.

See `references/verification-guide.md` and `references/materials-and-use-cases.md` for thresholds, limits and material data.
