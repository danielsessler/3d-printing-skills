# 3d-printing-skills

Agent skills for **creating new printable STL files** and **verifying whether a print will succeed** for its actual use case — while using as little material as is safely possible. FDM only (v1), local-only, headless, cross-agent `SKILL.md` layout.

## Skills

| Skill | What it does |
| --- | --- |
| [`setup-3d-printing`](skills/setup-3d-printing/SKILL.md) | Bootstraps the shared Python env, detects installed slicers (**Bambu Studio, OrcaSlicer, PrusaSlicer**) and real machine/process/filament presets, writes user-level config. Asks before any system install; never hardcodes hardware. |
| [`make-stl`](skills/make-stl/SKILL.md) | Intake → **pick from up to four ideas** → **approve one draft** (picture, 3D view, short spec) → parametric `build123d` source (`part.py`) → print-oriented STL seated at Z=0 → material-saving pass → verification before handoff; also edits existing scripts/STLs. |
| [`verify-print`](skills/verify-print/SKILL.md) | Standalone checks on STL/3MF/OBJ/PLY/STEP: mesh/bed/overhang/thin-wall/fits/use-case/material/safety, what improved since the last run, what can still be improved (including splitting a part), optional headless slicing for a **READY (sliced)** verdict. |

Shared engine: one Python package (`threedps`, console command `3dps`) bundled in the setup skill and installed into a user-level venv — so the skills stay portable and work from any project.

## Install

**Any agent** (Claude Code, OpenCode, Codex, Cursor, …) using the Vercel skills CLI, or copy the skill folders into your agent's skills directory:

```bash
npx skills add danielsessler/3d-printing-skills
```

Or copy `skills/<name>/` into your agent's skills folder (for this environment: `~/.agents/skills/`).

Then ask the agent to run **setup-3d-printing** (or run it yourself). Run it again after updating the skills, so the installed engine matches:

```bash
python3 skills/setup-3d-printing/scripts/setup.py
```

It creates `~/.local/share/3d-printing-skills/venv` (Python 3.12 via `uv`; `printlint` pinned to git tag v0.7.0, the other dependencies use bounded version ranges: build123d, trimesh, manifold3d, numpy, scipy, rtree, lxml, opencv), installs `3dps`, and reports detected slicers. `doctor` distinguishes engine health (`ok`) from `sliced_ready` (slicer installed + workshop configured); static verification works without a slicer. Then configure the workshop with the agent (or directly):

```bash
<venv>/bin/3dps setup detect --json
<venv>/bin/3dps setup presets --backend <backend> --kind machine --match "<printer>"
<venv>/bin/3dps setup configure --backend <backend> --printer "<printer model>" --nozzle 0.4 --material pla --bed-type "<build plate>"
```

Setup also asks how improvements should be applied: `ask` lets you pick each change, `auto` lets the agent apply safe geometry fixes. Change it any time with `3dps setup preferences --improvements ask|auto`. Use `--enclosure yes|no` to record whether the printer is enclosed.

Ask before installing a slicer. Use an already-installed one; only install OrcaSlicer if none exists and the user has no preference.

## Usage

### Design workflow (`make-stl`)

Pictures come first, because a wrong height, side or idea is obvious in a picture and easy to miss in text:

1. **Ideas** — the agent sketches up to four clearly different solutions in one picture, each alone and in use, and the user picks or mixes them. Four is the limit: when the solution is clear, it shows fewer or goes straight to the draft.
2. **Draft** — one detailed picture of the pick (in use, cut open, with sizes marked and guesses in red), a 3D view to turn around, and a short spec. It is labelled **DRAFT — NOT VERIFIED**. The agent asks about every guess that changes shape, fit or strength and waits for approval.
3. **Final build and verify** — only then does the agent build the parametric part, export `part.stl`, run `3dps verify` and report honestly.
4. **Strength** — the agent slices the part at `light`, `normal` and `strong` and the user chooses with real grams and minutes.

Small changes to existing dimensions need only one approval of a short change note. If feedback questions the idea itself, the agent goes back to step 1. The full instructions are in [`skills/make-stl/SKILL.md`](skills/make-stl/SKILL.md).

```bash
# Create a job folder (brief.json + parametric part.py)
3dps init-job cable-clip --use-case dirty-workshop --material petg
# edit part.py, then:
<venv>/bin/python print-jobs/cable-clip/part.py
<venv>/bin/3dps verify print-jobs/cable-clip/part.stl --brief print-jobs/cable-clip/brief.json

# Verify an existing model (standalone)
3dps verify bracket.stl --use-case mechanical-load --material petg --slicer auto

# Static only / no slicing
3dps verify part.stl --no-slice

# Pieces of a split part: also checks the budget for all pieces together
3dps verify part_a.stl part_b.stl --brief brief.json

# Picture and 3D view of a rough draft, without any check
3dps preview draft.stl --with bottle=bottle.stl --cut x=20 --front +y
# Compare up to four models side by side
3dps preview now.stl new.stl --label Now --label New

# Do the parts really fit? One file per part, in the assembled position
3dps fit box.stl lid.stl --brief brief.json --slide lid=z:20

# Hole sizes for screws, nuts, inserts and bearings
3dps hardware M3

# Outline of a real object from a photo: sheet, tracing, test on paper
3dps trace mat --paper a4
3dps trace photo photo.jpg --name pliers --thickness 12
3dps trace sheet pliers.outline.json --gap 0.5 --gap 1

# Log how a print came out; later checks learn from it (local file)
3dps log add part.stl --result success --solved warping --fix "8 mm brim" --fit lid=good
3dps log show

# Grams and time at light, normal and strong
3dps strength part.stl --brief brief.json
```

Each run prints a short summary: verdict, material and time saved since the last and first run, and what can still be improved. When a test cut shows that separate pieces need clearly less support, it suggests splitting the part to screw or glue together.

It also points out thick areas where a cavity would really save plastic, after counting the extra walls. The agent reviews each feature against the brief and asks about any that seem to serve no purpose.

Generated files stay in `<file-dir>/3dps-output/<stem>/` (`part.step/` and so on for formats other than STL), which ignores itself in git: one `report.json` and one before/after picture (`changes.jpg` and `.svg`), overwritten each run, plus `ready.3mf` and G-code when sliced (`--preview` adds an SVG). `brief.json`, `part.py` and `part.stl` are your sources and are not ignored. A custom `--out DIR` is not ignored either.

**Verdicts / exit codes**: `READY (sliced)` or `PASS (static)` → 0; `CAUTION — TEST FIRST` → 1; `FAIL` → 2; `NEEDS SUPPORTS` → 3.

| Tier | Meaning |
| --- | --- |
| `FAIL` | Won't print / fails the use case: broken/non-volume mesh, too big, floating bodies, body mismatch, supports required but refused, walls below floor, fit too tight, slice failed, whole-job budget exceeded (sliced) |
| `NEEDS SUPPORTS` | Nothing is broken, but the part needs supports and the user has not decided about them (`supports_allowed` is `null`). Not a pass and not sliced: offer a redesign, another orientation or a split first, then supports with their cost |
| `CAUTION — TEST FIRST` | Printable but uncertain or suboptimal: supports approved but not sliced yet, long bridges, marginal walls, material mismatch, uncalibrated/declared fits, slicer warnings, heuristic or unverified budget overrun, slicer missing grams/time, thin-wall check failed, printlint error, **or any safety gate** (a ceiling, never a pass) |
| `PASS (static)` | Static checks pass, not sliced (or slice unavailable due to preset/config mismatch) — never "will print" |
| `READY (sliced)` | Static pass + slice succeeded with **validated** real presets + G-code readback confirms requested supports/settings + measured grams/time reported + no warnings + whole-job totals within budget + no safety gate |

Safety gates (food, child toys, medical, mains, pressure, overhead, safety-critical) always cap the verdict at CAUTION and never certify — CAUTION from a gate is not a passing grade. Geometry checks are heuristics; physical strength/fit/safety still require real testing.

**Slicer honesty**: before slicing, presets are validated against the brief (printer, nozzle, compatibility, filament type); mismatches skip slicing (static verdict) rather than slicing a different machine. Each slice runs in a fresh staging directory so stale G-code can never produce READY, and the G-code config block is read back to confirm requested supports/perimeters/infill/layer height. Bambu Studio/OrcaSlicer bed type defaults to `Textured PEI Plate` (configurable). Reports include `profiles_used`, effective settings, bed type and whole-job totals.

### Material saving & use cases

Every brief carries use case, environment, load/abuse, safety, printer/nozzle/material, supports allowed, fits, quantities, budgets (`max_material_g`, `max_time_min`, `max_cost` + optional `material_cost_per_g`), efficiency priority, and optional minimum-material lightweighting (`minimize_material`, `cutout_shape`: `organic` Voronoi / `hexagon` / `circle` / `square`; the skill asks whether the user wants minimum material and which shape). `strength` (`light`, `normal`, `strong`) is the user's choice of walls and infill instead of the preset; less than the preset suggests is reported as a warning. Presets:
`decorative`, `household`, `dirty-workshop` (rough/abusive/grime → sturdy), `outdoor`, `mechanical-load`, `flexible`, `food-contact`, `child-toy`.

Both skills run a material-saving pass: avoid supports by geometry, shell+infill instead of solid, classify true bridges vs cantilevers, report estimated/sliced grams (part + supports + purge + coupon) and time, show trade-offs, and **never silently go below the use-case strength floor** (no infill-below-floor tips). Whole-job budgets count quantity × per-copy + coupon; when slicing is available the generated coupon is sliced too. Unmeasured budgets/price cap at CAUTION.

When the user wants minimum material, `make-stl` asks for a cut-out shape (`organic` Voronoi, `hexagon`, `circle`, `square`) and uses `3dps lighten` to add symmetrical cut-outs to wide, thin sections. Thick parts are mostly sparse infill, so cut-outs there can use more plastic; the tool keeps the solid part unless it estimates at least 10% saved. Cut-outs are vertical Z holes (support-free) with a solid border and generous struts, mirrored across symmetry axes when the footprint is symmetric. Moderate reductions (`--style cells`, target ~20–25%, cap ~30–35%) leave isolated holes; larger reductions automatically switch to `--style skeleton` (target ~50%, cap ~65%, larger cells, thicker struts) which opens all cells into an organic branching rib network plus border — the topology-optimised-bracket look. Skeleton is a heuristic geometric rib network, **not FEA/load-case topology optimization**; keep anchors solid and load-test structural parts. It is geometry lightweighting (slicers have no Voronoi infill; gyroid sparse infill still applies). Baseline and lightened STLs are both verified and the sturdier result wins unless material/time genuinely improves without lowering the verdict.

### Calibration

```bash
3dps coupon     # writes 3dps-output/coupon.stl: fit peg and sockets, clearance holes, wall tabs, bridge, overhang fins
3dps lighten print-jobs/cable-clip/part.stl -o print-jobs/cable-clip/part_light.stl --brief print-jobs/cable-clip/brief.json --shape organic [--style skeleton]
3dps calibrate record --material petg --clearance-kind snug --clearance-mm 0.15
3dps calibrate show
```

User calibration overrides built-in heuristics (clearance/overhang; flow multiplier applied when slicing; `shrinkage_pct` recorded for reference only; values apply per material and nozzle). Inputs are validated: NaN/bool-string/negative values are rejected.

## Where state lives

| Purpose | Default | Env override |
| --- | --- | --- |
| User config (printer, slicer presets, calibration) | `~/.config/3d-printing-skills/` | `THREEDPS_CONFIG_DIR` |
| Shared data/venv | `~/.local/share/3d-printing-skills/` | `THREEDPS_DATA_DIR` |
| Shared venv | `<data>/venv` | `THREEDPS_VENV` |

The repo ships defaults/references/skills/scripts only; no personal setup is baked in.

## Layout

```
skills/
  setup-3d-printing/
    SKILL.md
    scripts/setup.py                  # stdlib-only bootstrap (uv, venv, pip install)
    package/                          # shared threedps engine + data (pyproject)
    references/config-and-profiles.md, slicers.md
  make-stl/
    SKILL.md
    references/design-rules.md, build123d-cookbook.md, materials-and-use-cases.md
  verify-print/
    SKILL.md
    references/verification-guide.md, materials-and-use-cases.md
tests/                                # pytest + generated synthetic STL fixtures
```

## Development

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e skills/setup-3d-printing/package pytest pyyaml
.venv/bin/pytest
```

Tests cover mesh measurements, fixtures (good cube, missing face, flipped normal, thin wall, overhang T, floating island, bed overflow, multi-body), use-case/material/safety/budget rules, material estimate, coupons, helpers, ideas and drafts, strength, previews, CLI, and an optional real-slicer integration test that runs when a slicer is installed.

GitHub Actions runs the tests on every pull request. `evals/run.py` checks agent behaviour with an agent and judge of your choice; see [`evals/README.md`](evals/README.md).

## Licence

MIT. Built on ideas and public references from MIT-licensed projects (printlint, stl-doctor, pre-3d-print-check, print3d-designer) and the structure of 3dp6-print-workflows (reference only; non-commercial — no code copied).
