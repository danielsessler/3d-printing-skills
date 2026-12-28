---
name: make-stl
description: Design, revise and export a new printable STL (or edit an existing parametric model/STL) with build123d, driven by a print brief (use case, environment, loads, material, supports, fits, material-saving rules and safety gates), then verify before handoff. Use whenever the user asks to create, design, modify, resize or fix a 3D-printable part or STL — even if they do not explicitly ask for verification. New designs need user approval of a written specification and then of a quick visual draft; small changes need one approval.
license: MIT
---

# Make an STL

Create print-ready parametric models in code, minimise material without dropping below the use-case strength floor, and **always verify before handoff**.

## Workflow and approval gates

Follow this order and **stop at each approval gate**:

1. **Intake** → build the print brief.
2. **Specification** → write the spec in chat; **wait for explicit user approval** before creating the job folder or writing model code.
3. **Quick draft** → after spec approval, show a fast rough visual of how the final part could look; **wait for explicit user approval** before building the final STL.
4. **Final build → verify → hand off** → only after draft approval, build the real parametric part, verify it and report.

Never treat silence, a partial reply, or an unrelated message as approval. Do not skip a gate unless the user explicitly tells you to skip that specific gate, or the change qualifies for the short path below. If requirements change, revise the spec and return to the spec gate (then redo the draft). After draft approval, verification-driven fixes inside the approved spec and the normal improvement rules (including `auto` items) do not need a new draft; changes that need the user's consent (supports, material, fits, budgets, removal, hollowing, splitting, reorienting loaded parts) or otherwise change the approved shape or features need approval as follows.

| Change | Approval |
| --- | --- |
| New part, new or removed feature, changed layout or function | Spec, then draft |
| `HOLLOW`, `SPLIT`, or removing a feature the user picked from the improvement list | The pick approves the spec; show a draft of the new shape before building |
| **Small change**: only existing dimensions, hole sizes or wall thicknesses, keeping every feature, the material, the supports policy and the way it carries load | One approval of a short "what changes, what stays" note; no draft |
| Settings only (material, supports, budget, walls) | One approval of the stated trade-off |
| `auto` items, or a fix inside the approved spec | None |

If a small change turns out to need anything from a higher row, stop and use that row.

## Preconditions

Use the shared environment created by `setup-3d-printing` (default `~/.local/share/3d-printing-skills/venv`, or `$THREEDPS_VENV`). Check with:

```bash
<venv>/bin/3dps doctor --require 0.4.0
```

If `doctor` rejects `--require` or reports `engine_version` as too old, the engine is older than this skill: re-run `setup-3d-printing`'s `scripts/setup.py` before continuing.

If the Python environment is missing, run the `setup-3d-printing` workflow first (it asks before system installs). A configured slicer is **not** required to design/export or statically verify — `doctor` separates engine health (`ok`) from `sliced_ready`; static verification reaches `PASS (static)`, while `READY (sliced)` needs a configured slicer (ask before installing one; never install another slicer while one exists).
Inside generated scripts the helper library is importable as `threedps.helpers` (run the script with `<venv>/bin/python`).

## 1. Intake — build a print brief

Reuse anything the user already said. Ask **at most 3 blocking questions at a time**, each with a recommended default. Never guess a blocking unknown silently; fill non-blocking gaps with defaults and list them in `brief.assumptions`.

Questions that matter (map to `brief.json` fields):
- **What is it for?** → `use_case`: `decorative`, `household`, `dirty-workshop` (rough, grimy, knocked-about workshop use → must be sturdy), `outdoor`, `mechanical-load`, `flexible`, `food-contact`, `child-toy`. Aliases like `dirty`, `rough`, `toy`, `flex` are accepted.
- **Where/how long does it live?** → `environment` (`indoor`, `outdoor`, `wet`, `chemical`, `dishwasher`, `hot`) and `max_service_temp_c` if known.
- **What forces/abuse?** → `load` (`none`, `light`, `static`, `dynamic`, `impact`) and `load_direction` (`xy`, `z`, `unknown`); mention dirty/rough use. `mechanical-load` parts stay at CAUTION until load and direction are declared.
- **Dimensions, fits, assembly?** → exact sizes, `size_mm` (approved outer size `[x, y, z]`; verify fails on a mismatch, which catches wrong units; leave it out when one brief covers several pieces), `clearances` (e.g. `[{"name":"lid","kind":"snug","designed_mm":0.15}]`: `designed_mm` is the per-side gap in the model, `measured_mm` only a caliper reading of a printed part), `moving_parts` (each needs a `sliding` or `rotating` clearance), `bodies` (if print-in-place/multi-body is intended), `quantity`.
- **Printer/nozzle/material?** → `printer`, `nozzle_mm`, `layer_height_mm`, `material`. If it is omitted, the workshop default is used when it suits the use case and environment; otherwise verify checks with the recommended material and warns (`MAT-008`), so tell the user and set `material` once they decide. Use `3dps presets --json` for the material/use-case table; if the user has no preference, recommend from the use-case preset.
- **Supports OK?** → `supports_allowed` (default false; avoid supports by design).
- **Visible faces?** → `cosmetic_priority` (`low`, `medium`, `high`); `high` warns when supports would mark the part.
- **Material/time/cost budget?** → `max_material_g`, `max_time_min`, `max_cost` (also set `material_cost_per_g` or config `defaults.price_per_g`, otherwise cost budget is unverified/CAUTION), `efficiency_priority` (`strength_per_gram`, `balanced`, `material`, `time`), `coupon_requested` (coupon material/time counts toward the job budget; sliced actual when a slicer is available).
- **Minimum material / cut-outs?** Ask explicitly: *"Do you want minimum material? If yes, what cut-out shape should I use: organic (Voronoi), hexagonal, circle, or square?"* Set `minimize_material: true` and `cutout_shape` (default recommendation: `organic` Voronoi-style; aliases like `hexagonal`/`voronoi` are accepted and normalized). If no, leave `minimize_material: false`. Say up front that cut-outs mainly help wide, thin plates: a thick part is already mostly sparse infill inside, so cut-outs there use more plastic. Keep a **stability bias** (sturdier rather than barely strong) and the use-case strength floors.
- **Safety category?** → `safety_category` (`none`, `food`, `child`, `medical`, `mains`, `pressure`, `overhead`, `safety-critical`). If non-none or a gated use case, tell the user clearly that the print cannot be certified and required testing/professional input.

If the user has no use case in mind, confirm the preset you are assuming (e.g. `household`), because it sets wall/infill/orientation floors.

## 2. Specification — approval gate 1

**Before creating the job folder, writing geometry code, or exporting any model**, present a concise specification in chat and ask the user to approve it. Keep it short and scannable. Cover:

- **Function and requirements**: what the part is for, how it is used, fixed dimensions, fits/interfaces, moving parts, quantity and body count.
- **Use case and constraints**: use-case preset, environment, load/abuse, safety category and any high-risk caveat.
- **Manufacturing choices**: printer/nozzle/material (or recommended material), supports policy (default no), material-saving goal and cut-out shape (if requested), splitting/assembly if intended.
- **Budgets**: material/time/cost limits, efficiency priority and whether a coupon/test print is included.
- **Assumptions and scope**: defaults you filled in, open questions, and what is explicitly out of scope.
- **Acceptance criteria**: what the final build must satisfy (for example the required `3dps verify` result, fit checks, coupon or physical load test).

Resolve blocking unknowns first (at most 3 questions at a time, each with a recommended default). If the user already supplied the details, reflect them back and state the assumptions. **Stop and wait for explicit approval.** Do not call `init-job`, create `part.py`/`part.stl`, or start designing while the spec is unapproved. If the user requests changes, revise the spec and ask for approval again.

## 3. Create the job folder (after spec approval)

```bash
<venv>/bin/3dps init-job <slug> --use-case <preset> --material <material-or-omit> --description "<one line>"
```

Default output: `./print-jobs/<slug>/` with `brief.json` and a parametric `part.py` template (override with `--out`). Slug must be a safe name (no path separators); existing jobs are **not overwritten** — `init-job` refuses if `brief.json`/`part.py` exist, and `--force` rewrites only `brief.json` while preserving an edited `part.py`. Edit `brief.json` so it reflects the user's answers; keep `assumptions` explicit. Unknown or misspelled fields are rejected; free-form notes go in `assumptions`. The saved brief records which fields were user-set so unset printer/nozzle/layer/material fields can follow the workshop config. Leave the `part.py` template alone until the draft is approved (use a separate draft file/folder for the quick draft).

## 4. Quick draft — approval gate 2

After the spec is approved, make a **super quick draft** that shows how the final outcome could look. This is a fast look-and-feel check, not a finished design and not the final STL.

- Keep it deliberately rough: show the main envelope, proportions, key features, print orientation and (when helpful) attachment/assembly layout. Use simple primitives or a rough sketch; skip cosmetic details, fillets, precise tolerances and material-saving cut-outs unless they are essential to understand the shape.
- Export the rough shape to `print-jobs/<slug>/draft/draft.stl` and draw it, then show the picture with a one-line description:
  ```bash
  <venv>/bin/3dps preview print-jobs/<slug>/draft/draft.stl --title "<name>"
  ```
  It writes `draft.jpg` and `.svg`, labelled DRAFT — NOT VERIFIED, and runs no checks. If you cannot render an image, use a few clear bullets describing the rough form; never claim a preview exists when it does not.
- Label it clearly **DRAFT — NOT VERIFIED**. Do not run full verification, slicing, lightweighting, fit/coupon checks or the material-saving pass, and do not report a verdict, grams or print time. A rough scratch mesh is fine only in a draft location (for example `print-jobs/<slug>/draft/`); do not write `part.stl` or present the draft as the deliverable.
- The draft must match the approved spec. If drafting reveals a missing decision, surface it instead of silently deciding.
- Show the draft and ask the user to approve it or request changes. If they request changes, update the draft (and the spec first if requirements changed) and ask again. **Do not start building the final part or export `part.stl` until the user explicitly approves the draft.**

## 5. Design the final part

Only after the draft is approved, build the real parametric model. Keep the approved geometry and constraints from the spec and draft; the notes below cover printability, use case and material saving.

Work in millimetres, Z up, print orientation, **seated at Z=0**. Declare key dimensions as named variables at the top of `part.py`; derive other sizes from them.

Rules of thumb (details and numbers in `references/design-rules.md` and `references/materials-and-use-cases.md`):
- **Floors from the use-case preset** (`3dps presets --json`): minimum wall thickness, perimeters, infill %, support policy, orientation priority. `dirty-workshop` = sturdy/impact-tolerant (≥1.6 mm walls / 3–4 perimeters, ≥25% infill, impact-friendly material like PETG/ASA, load along layers).
- **Supports**: avoid by design by default. Keep overhangs within the material limit (often 45° from vertical; PLA ~50°); use chamfers, teardrops for horizontal holes, split parts along hidden planes, or rotate. When a shape cannot print cleanly in any orientation, **suggest printing it as several pieces** to screw or glue together (see Splitting below). Never rely on supports unless the user allows them or confirms after you show the cost.
- **Strength follows layers**: FDM parts are weakest across Z. Orient so tension/impact runs in XY; add fillets/ribs at stress risers; avoid loading screw bosses/necks across layers. Geometry checks are heuristics — tell the user a physical load test is required for structural parts.
- **Fits**: default 0.2 mm per side clearance for sliding/removable fits; holes for M3 ≈ 3.4 mm; declare each fit in `clearances` with `designed_mm` and print a test coupon when uncertain. Never assume a joint's intent — it is declared by the user.
- **Large ABS/ASA/PA parts and all PC**: need an enclosure (`MAT-009`). Ask whether the printer has one and save it with `3dps setup preferences --enclosure yes|no`.
- **Material choice**: match environment (UV → ASA/PETG, not PLA in sun; heat → ABS/ASA/PA/PC; tough/rough → PETG/ASA; flex → TPU). Check `3dps presets --json`.
- **Material saving**: prefer shell + infill over solid blocks; avoid supports via geometry; keep walls at the use-case floor (not below); hollow/tray where appropriate; split oversized or overhang-heavy parts; use a small test coupon instead of reprinting the whole part blindly. Always show the trade-off ("saves X g/time, reduces Y") rather than silently weakening the part.
- **If `minimize_material` is true — symmetric cut-outs with stability bias**: after the base solid is correct, try cellular cut-outs on wide, thin sections using `3dps lighten` (or `threedps.lightweight.lighten_stl` inside `part.py` so it stays reproducible):
  - Ask/use the user's chosen `cutout_shape`: `organic` (Voronoi), `hexagon`, `circle` or `square`; default `organic`. Patterns mirror across the footprint's centre axes when it is symmetric ("auto" symmetry); keep that symmetry when possible.
  - **Net saving first**: each opening removes sparse infill but adds solid walls. `lighten` compares the estimated print and keeps the solid part unless it saves at least 10%. As a guide, `cells` pays off up to about 3 mm thick and `skeleton` up to about 5 mm (about 10 mm at 30% infill). Print time can rise even when plastic drops. For thicker parts use a pocket, ribs or a thinner section. Use `--allow-no-saving` only when the user wants the look. The percentages below are solid volume, not filament.
  - **How much reduction? Two styles**:
    - Moderate (`--style cells`, default up to ~35%): isolated symmetric cut-outs. Defaults: target ~20% for `dirty-workshop`/`mechanical-load`/`outdoor`/`child-toy`/`food-contact` else ~25%, hard cap 30%/35%, struts ≥2.4 mm (higher for sturdy use cases), border ≥2.5 mm.
    - Large reduction (`--style skeleton`, auto-selected when target >35%): opens *all* cells to leave an organic branching rib network plus solid border — this is what large volume reductions look like (similar in spirit to topology-optimised mounts like Syncros INSPIR3D, not uniform swiss-cheese holes). Use `organic` shape and larger cells (`--cell-mm 16` default), thicker struts (≥2.8 mm default, higher for sturdy use cases), border ≥3 mm, target ~50% with hard cap 65% (up to 75% only with explicit user consent). **This is a heuristic geometric rib network, not FEA/load-case topology optimization.** Real topology optimisation needs loads, fixtures and an FEA solver; say so. For structural parts keep mounts/bosses/load paths solid and require a physical load test.
    - Pass `--brief brief.json` so defaults are derived from the use case; `--style auto` chooses cells ≤35% target and skeleton above. Default axis Z (vertical holes = support-free for FDM).
  - Place cut-outs only in wide, unloaded areas — **never** through load-bearing necks, screw bosses/holes, mating/sealing faces, threads, fits, cosmetic faces or thin walls; keep the solid border and struts. If the part has such features, keep cut-outs away manually or reduce the target/skip lightweighting.
  - Slicers have **no Voronoi infill pattern**; `lighten` cuts geometry, while normal sparse infill (gyroid is isotropic and closest in spirit) still applies. Do not claim a Voronoi infill setting.
  - **Prove the saving**: verify both the baseline STL and the lightened STL (`3dps verify ... --brief ...`), compare material/time (sliced when available) and verdicts; keep the lightened version only if it reduces material/time and does **not** lower the verdict or lose the strength margin (same use-case floors, no new thin-wall/overhang failures). If the lightened part is not clearly better, keep the sturdier baseline or try another shape/fewer cut-outs. Never reduce walls/infill below floors to force savings.
- **High-risk uses** (food, child, medical, mains, pressure, overhead, safety-critical): still model/verify geometry if asked, but do not claim safety; state certification limits. The safety gate is a ceiling that caps the verdict at CAUTION, never a passing grade.

Useful helpers (from `threedps.helpers`): `box`, `cylinder`, `tube`, `hole`, `clearance_hole`, `teardrop_hole`, `tray`, `tray_lid`, `bracket_plate`, `l_bracket`, `at`, `seat`, `bounding_box_mm`, `export_part`, `check_export`. See `references/build123d-cookbook.md`.

### Removing and hollowing material

Before exporting, go through every feature in `part.py` and name its purpose: load, fit, fastening, clearance, stiffness, printability or looks.
- **New design**: leave out anything without a purpose. Add no decorative or "just in case" features the user did not ask for.
- **Existing part**: list features with no evident purpose, with location and expected saving, and ask before removing them. Record confirmed purposes in `brief.assumptions`.
- **Thick areas**: use ribs, a pocket or a thinner section where nothing needs the bulk. Do not hollow by habit: a solid model already prints as walls plus sparse infill, and a cavity adds walls of its own. `3dps verify` reports `HOLLOW` when the net saving is worthwhile. Ask first, keep walls at the reported thickness, and keep solid material around screws, inserts and load paths.

Re-verify afterwards and report the grams saved.

### Splitting into pieces

Suggest a split when it removes supports, avoids a long sagging bridge, gives a visible face a better finish, lets each piece print in its strongest orientation, or makes an oversized part fit. `3dps verify` tests cuts and reports a worthwhile one as `SPLIT`; you may also propose one from the design itself.

Always ask first, because it adds assembly work and a seam. Offer **screws** (strong, can be reopened) or **glue** (simple, permanent). Then, in `part.py`:
- cut on a hidden or natural edge and keep the joint out of the main load path;
- add alignment pins, plus screw holes if screwed (recipe in `references/build123d-cookbook.md`);
- export one STL per piece (`part_a.stl`, `part_b.stl`), each in its own print orientation, and verify them together with `3dps verify part_a.stl part_b.stl --brief brief.json`: this checks each piece and compares the budgets with their sum.

### Editing existing work

Use the approval table above. A small change needs one approval of a short **delta spec** ("what changes, what stays"). Anything larger also needs a **quick draft** of the changed form before you re-export the final STL.

- **Existing parametric script**: after approval, keep editing variables; re-export and re-verify. Don't edit the mesh to pass a check.
- **Existing STL**: after approval of the intended geometry change, apply light operations without a CAD source:
  ```bash
  <venv>/bin/3dps mesh transform in.stl -o out.stl --rotate 0,0,90
  <venv>/bin/3dps mesh boolean base.stl cutter.stl -o out.stl --op difference
  <venv>/bin/3dps lighten base.stl -o light.stl --brief brief.json --shape organic
  ```
  (`mesh orient` applies a suggested orientation, which ignores strength, so ask first for loaded parts; booleans use manifold3d; input untouched; `lighten` refuses to overwrite its input). If the source CAD exists, change the source instead; for lightweighting call `lighten_stl` from `part.py` after exporting a base STL so the job stays reproducible.

## 6. Export

In `part.py`:

```python
from pathlib import Path
from threedps.helpers import *

def build():
    body = box(40, 25, 12)
    body = hole(body, 3.4, 20, 12.5)
    return body

if __name__ == "__main__":
    out = Path(__file__).with_name("part.stl")
    export_part(build(), out)          # STL, print orientation, seated Z=0
    print(check_export(out))           # watertight / extents / volume
```

Run with `<venv>/bin/python part.py`. STL is required; STEP can be exported alongside via `export_part(part, "part.step", fmt="step")` when a B-rep is wanted.

## 7. Verify before handoff (required)

```bash
<venv>/bin/3dps verify ./print-jobs/<slug>/part.stl --brief ./print-jobs/<slug>/brief.json
```

This runs static checks + use-case/material rules + material-saving report and, when a slicer is configured, a headless slice for a **READY (sliced)** verdict. The printed summary is the report; read it even when the exit code is 1 (CAUTION) or 2 (FAIL). Generated files stay in the git-ignored `3dps-output/` folder beside the part. **Do not write extra report, summary or notes files.**

The summary ends with `Can be improved (mode: ask|auto)`, following the user's setup choice:
- **ask**: show the list with expected savings and apply only what the user picks.
- **auto**: apply items tagged `auto` in `part.py` and re-verify, for at most 3 rounds; still ask about items tagged `ask user`.

By verdict:
- **FAIL** → fix the CAD source and re-export until it clears (or stop and ask the user if the fix needs a design/orientation/support decision they should make). Never mute checks to pass.
- **CAUTION — TEST FIRST** → explain the warnings; if a test coupon is recommended, generate one (`3dps coupon`, written to `./3dps-output/`) and count its material/time (when slicing is available, requesting `coupon_requested: true` slices the coupon and includes it in whole-job totals); if supports are the issue, redesign first — enabling `supports_allowed: true` requires explicit user confirmation and even a successful supported slice stays CAUTION (`SUP-001` warning) until supports are removed.
- **PASS (static)** / **READY (sliced)** → report the verdict honestly (sliced beats static; static never proves fit/strength; READY requires validated presets, clean G-code readback, reported grams/time and whole-job budgets within limits).
- If the material budget is exceeded, use whole-job totals (quantity × per-copy + coupon, sliced when available; otherwise heuristic) and apply savings tips without going below the use-case floors; never suggest lowering infill below the preset floor — show the trade-off and ask the user which constraint to relax.

## 8. Hand off

Keep it short, in chat. Tell the user:
- the verdict and the file to print (sliced `ready.3mf` if available, otherwise `part.stl`), plus `part.py` for later edits,
- **what improved** across the runs: grams, percent and time saved since the first version, and issues fixed (sliced or estimated, as the tool states),
- the before/after picture `3dps-output/part/changes.jpg`, shown inline if possible,
- **what can still be improved**, with the saving and trade-off of each option, including possibly unnecessary features and hollowing,
- assumptions, what is unverified (strength, safety, exact fit), and the next step (coupon, load test or print).
