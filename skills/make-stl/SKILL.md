---
name: make-stl
description: Design, revise and export a new printable STL (or edit an existing parametric model/STL) with build123d, driven by a print brief (use case, environment, loads, material, supports, fits, material-saving rules and safety gates), then verify before handoff. Use whenever the user asks to create, design, modify, resize or fix a 3D-printable part or STL — even if they do not explicitly ask for verification. New designs start with a picture of up to four different rough solutions to pick from, then one approval of a detailed visual draft; small changes need one approval.
license: MIT
---

# Make an STL

Create print-ready parametric models in code, minimise material without dropping below the use-case strength floor, and **always verify before handoff**.

## Workflow

Show pictures early and often: a user spots a wrong height, side or idea in a picture at once, and misses it in text.

1. **Intake** → ask only what you need to sketch ideas.
2. **Ideas** → one picture with up to four clearly different solutions; **wait for the user's pick**.
3. **Draft** → one detailed picture of the pick, a 3D view and a short spec; **wait for explicit approval** before building the final STL.
4. **Final build → verify → hand off**.

Never treat silence, a partial reply, or an unrelated message as a pick or approval. Skip a step only when the user says so or the table below allows it. After draft approval, fixes inside the approved draft and the normal improvement rules (including `auto` items) need no new draft; anything that needs the user's consent (supports, material, fits, budgets, removal, hollowing, splitting, reorienting loaded parts) or otherwise changes the approved shape does.

| Change | What to show |
| --- | --- |
| New part, or a changed layout, function or look | Ideas, then draft |
| One new or removed feature with an obvious solution | Draft |
| `HOLLOW`, `SPLIT`, or removing a feature the user picked from the improvement list | Draft of the new shape |
| **Small change**: only existing dimensions, hole sizes or wall thicknesses, keeping every feature, the material, the supports policy and the way it carries load | One approval of a short "what changes, what stays" note; no draft |
| Settings only (material, supports, strength, budget) | One approval of the stated trade-off |
| `auto` items, or a fix inside the approved draft | Nothing |

If a small change turns out to need anything from a higher row, stop and use that row.

### Ask before assuming

- Ask about every guess that changes the **shape, fit or strength**: sizes you could not look up, which side faces the user, left or right, how the part is held, what it has to carry. List all other guesses in one short line.
- Ask at most 3 questions at a time, each with a recommended default, besides "which one?" or "OK to build?". Bundle what one answer settles: a product name or one photo with a ruler replaces several measurements. Use your question tool when you have one. If a question stays unanswered, go on with the default and keep it marked as a guess.
- Ask **about what is in the picture**, never just "approve?". Good questions: "Is the opening on the correct side?", "Is this height right, or is half enough?", "Can you still reach it with gloves?"
- If the user says "just assume", go ahead, mark those sizes as guesses in the picture.
- Say which size to measure first: the one that decides whether the part works.

### Showing pictures

Put every picture **in the chat**: inline if your interface can display images or HTML, otherwise open the file for the user (`open`, `xdg-open` or `start`). A file path alone does not count as showing it; if nothing else is possible, give the path and say so. Look at each picture yourself first: wrong side, floating pieces and mirrored shapes are obvious there. Always show the **whole part** first; a cut view is an extra, and many people cannot read one on its own.

## Preconditions

Use the shared environment created by `setup-3d-printing` (default `~/.local/share/3d-printing-skills/venv`, or `$THREEDPS_VENV`). Check with:

```bash
<venv>/bin/3dps doctor --require 0.8.0
```

If `doctor` rejects `--require` or reports `engine_version` as too old, the engine is older than this skill: re-run `setup-3d-printing`'s `scripts/setup.py` before continuing.

If the Python environment is missing, run the `setup-3d-printing` workflow first (it asks before system installs). A configured slicer is **not** required to design/export or statically verify — `doctor` separates engine health (`ok`) from `sliced_ready`; static verification reaches `PASS (static)`, while `READY (sliced)` needs a configured slicer (ask before installing one; never install another slicer while one exists).
`doctor` also shows the printer and its bed size. Leave its other open points (`[NEED]`) until they matter: ask for printer and material with the draft, and treat an improvement mode that is not chosen as `ask`. If someone else prints the part, plan for a 0.4 mm nozzle and a 220 mm bed, say so, and hand over the STL with the recommended settings.

Inside generated scripts the helper library is importable as `threedps.helpers` (run the script with `<venv>/bin/python`).

## 1. Intake — build a print brief

Reuse anything the user already said, and look up sizes of known products yourself. For an unnamed product draw a typical one, say so, and ask for the model. Sketch the ideas in your **first reply** whenever you can, and ask your questions below the picture. Is there a deadline, or does someone else print it? Settle that first, because it rules out slow prints and second attempts. Otherwise ask first only when you could not even sketch without the answer, such as what the part is for. Find out **where it will stand or hang and from which side it is reached**: on a shelf, in a drawer, under a desk. With the ideas, ask only what decides between them or changes the overall size; leave everything else for the draft. Fill other gaps with defaults and list them in `brief.assumptions`.

Run `<venv>/bin/3dps log show` once: it lists what worked and failed in the user's earlier prints, such as gaps that fit and fixes that helped. Use that before general rules, and say so in half a sentence.

If exact sizes are missing, ask for a photo taken straight on with a ruler beside the object, which most people find easier than calipers. **Is the outline itself what matters** (a tool insert, a shadow board, a cradle for an odd shape)? Then trace it from a photo on a printed sheet: `references/tracing.md`. Ask for the outline too: "9 cm wide" can be round or square. Published sizes are outer sizes; the one that decides the fit, such as the thickness of a grip, usually has to be measured.

What the brief needs by the time you build (fields of `brief.json`):
- **What is it for?** → `use_case`: `decorative`, `household`, `dirty-workshop` (rough, grimy, knocked-about workshop use → must be sturdy), `outdoor`, `mechanical-load`, `flexible`, `food-contact`, `child-toy`. Aliases like `dirty`, `rough`, `toy`, `flex` are accepted.
- **Where/how long does it live?** → `environment` (`indoor`, `outdoor`, `wet`, `chemical`, `dishwasher`, `hot`) and `max_service_temp_c` if known. Before choosing PLA, ask whether it gets hot there: a sunny window, a car or a garage roof can pass 50 °C.
- **How strong?** → Choose the use case by what the part really carries. An everyday indoor holder, hook or organizer is `household`, **also when it hangs on a wall and holds something light, up to about a kilogram**. Keep `mechanical-load` for brackets, clamps, levers and parts that carry several kilograms or work against force. Parts that do the same job get the same use case. `strength` (`light`, `normal`, `strong`) is the user's own choice and replaces the walls and infill of the use case; leave it `null` until they choose (see Verify).
- **What forces/abuse?** → `load` (`none`, `light`, `static`, `dynamic`, `impact`) and `load_direction` (`xy`, `z`, `unknown`, relative to the print layers, not to how the part is used; `z` as soon as one important pull goes across them); mention dirty/rough use. `mechanical-load` parts stay at CAUTION until load and direction are declared.
- **Dimensions, fits, assembly?** → exact sizes, `size_mm` (approved outer size `[x, y, z]`, in any order; verify fails on a mismatch, which catches wrong units; leave it out when one brief covers several pieces), `clearances` (e.g. `[{"name":"lid","kind":"snug","designed_mm":0.15}]`: `designed_mm` is the per-side gap in the model, `measured_mm` only a caliper reading of a printed part), `moving_parts` (each needs a `sliding` or `rotating` clearance; a thing that is simply dropped in with play is `loose`; ordinary screw holes are not fits, so leave them out), `bodies` (if print-in-place/multi-body is intended), `quantity`.
- **Printer/nozzle/material?** → `printer`, `nozzle_mm`, `layer_height_mm`, `material`. If it is omitted, the workshop default is used when it suits the use case and environment; otherwise verify checks with the recommended material and warns (`MAT-008`), so tell the user and set `material` once they decide. Use `3dps presets --json` for the material/use-case table; if the user has no preference, recommend from the use-case preset.
- **Supports OK?** → `supports_allowed` (`null` until the user decides, then `true` or `false`; never write `false` as a guess). Avoid supports by design either way.
- **Visible faces?** → `cosmetic_priority` (`low`, `medium`, `high`); `high` warns when supports would mark the part.
- **Material/time/cost budget?** → `max_material_g`, `max_time_min`, `max_cost` (also set `material_cost_per_g` or config `defaults.price_per_g`, otherwise cost budget is unverified/CAUTION), `efficiency_priority` (`strength_per_gram`, `balanced`, `material`, `time`), `coupon_requested` (coupon material/time counts toward the job budget; sliced actual when a slicer is available).
- **Minimum material / cut-outs?** Ask when the user wants to save material or the part has wide, thin plates: *"Do you want minimum material? If yes, what cut-out shape should I use: organic (Voronoi), hexagonal, circle, or square?"* Set `minimize_material: true` and `cutout_shape` (default recommendation: `organic` Voronoi-style; aliases like `hexagonal`/`voronoi` are accepted and normalized). If no, leave `minimize_material: false`. Say up front that cut-outs mainly help wide, thin plates: a thick part is already mostly sparse infill inside, so cut-outs there use more plastic. Keep a **stability bias** (sturdier rather than barely strong) and the use-case strength floors.
- **Both rough and heavy?** When two use cases fit, take the one with the higher walls and infill, and the material of the rougher one.
- **Safety category?** → `safety_category` (`none`, `food`, `child`, `medical`, `mains`, `pressure`, `overhead`, `safety-critical`). If non-none or a gated use case, tell the user clearly that the print cannot be certified and required testing/professional input. Use `overhead` for anything heavy above people and anything that could fall from a balcony or window, and `child` for things made for children and for closures that must keep them away from something dangerous; say with the ideas that a printed lid is not a tested child lock.

## 2. Ideas — the user picks

**Look things up first** when the part touches an animal, a plant, food, health or a child: what harms them, and what has proven to work. Five minutes of reading can rule out an idea that looks good.

**Design for the printer, not for the picture.** An ordinary FDM printer lays down a 0.4 mm thread, layer by layer, from the bed up. It is good at closed walls, curves, twists, text and flat panels, and bad at thin free-standing sticks, cages, lace and anything that starts in mid-air. `draw_ideas` rates every idea (`easy`, `needs care`, `hard`) with its plastic and time, and writes that into the picture:
- **Rated `hard`? Redesign it before showing it**: thicker, fewer and larger openings, flat panels that are put together, another position on the bed. "Shapes an FDM printer likes" in `references/design-rules.md` has ways that stay beautiful.
- Show a `hard` idea only when it is worth it and nothing easier comes close: one at most, never as your recommendation, and say what will probably go wrong.
- At least one idea must be `easy`, and your recommendation is `easy` unless you explain why not.
- The rating is rough. Think through the print yourself as well: which side is on the bed, what hangs in the air, what wobbles, how many pieces someone has to print and put together.

Do not fall in love with the first solution. Before detailing anything, sketch **up to four clearly different solutions** and show them in one picture.

- **Compare the size with the print bed first** (`doctor` shows it). If the part is bigger, every idea must show how it is split or what is bought instead.
- **Different principle, not different decoration.** Vary how it holds (cup, cradle, clip, hang, magnet, strap), how it mounts, which way the object sits, one piece or several, or whether a bought part does the hard work. Include the simplest thing that could work and, if you have one, an unusual idea.
- **Four is the limit, not a target.** Show two or three when that is all that is worth comparing. Never pad with weak variants. When the solution is clear, or you cannot think of a real alternative, say so in one line and go straight to the draft.
- **Keep them small and rough**: a few boxes and cylinders each, minutes of work. No fillets, hooks in detail, tolerances or checks.
- **Ask of each idea: does it really do what the user wanted**, also when it is tipped, dropped, used wrongly, or when the object is taken out? A sketch that fails at that is not an option.
- **For something decorative the shape is the idea**, so give it more time: look for a story, a pattern from nature or an effect with light, and vary that. `vase` draws free-form bodies. Pass the `color` the user wants.
- **Show them in use**: add simple stand-ins for the object and what the part is attached to. If a desk, shelf or ceiling would hide the part, use `view="below"` or draw only a piece of it; for signs, cutters and other flat things use `view="top"`.
- **Is the part only a tool** (a cutter, stamp, mould, stencil, jig)? Then the user judges the **result**: draw the cookie or the print as well, large and the right way round. The tool itself must be mirrored; check that twice.
- **Things to buy** that belong to the solution (a board, a tube, a hook) go into `bought`, so they are not mistaken for printed parts or background. If a cheap ready-made product solves the whole problem, say so in one line.
- **Several printed pieces** are a mapping such as `{"box": box_shape, "lid": lid}`: each gets its own shade and name. Draw a lid or door open when it matters.
- **Ideas that differ on the inside** get a `cut=("x", 0)` as well; the whole part stays visible above it.
- One line each: the main advantage and the main drawback. Say which one you would pick and why.
- **Only the look is open** ("it looks boring")? Draw the looks side by side on the real part in the same way. If the user sends a link or photo, use it for one of them.

```python
# print-jobs/<slug>/draft/ideas.py, run with <venv>/bin/python
from pathlib import Path
from build123d import Rot
from threedps.draft import Idea, draw_ideas
from threedps.helpers import *

wall = at(box(160, 5, 220), -80, -5, -30)         # its surface is at Y=0, the user looks from +Y
bottle = cylinder(65, 200)                        # stand-ins only need the right size
cup = at(tube(76, 70, 50) + cylinder(76, 3), 0, 40, 0) + at(box(50, 5, 70), -25, 0, 0)
block = at(box(80, 5, 70), -40, 0, 0) + at(box(80, 76, 36), -40, 0, 0)
cradle = block - at(Rot(0, 90, 0) * cylinder(70, 200), -100, 40, 42)    # Rot turns a shape

print(draw_ideas(Path(__file__).parent / "3dps-output", [
    Idea("Upright cup", cup, "Easy to grab. Needs room above.", {"bottle": at(bottle, 0, 40, 3), "wall": wall}),
    Idea("Lying cradle", cradle, "Fits low shelves. The bottle can roll out.",
         {"bottle": at(Rot(0, 90, 0) * bottle, -100, 40, 42), "wall": wall}),
], title="Bottle holder: which direction?", front="+y"))
```

It writes `ideas.jpg` and adds the letters A to D itself. `front` is the side the user looks at. Fix every entry in `warnings`: it means things are drawn inside each other, which the picture hides. Ask the user to pick one, mix several, or reject them all. If they reject them, ask what bothers them and draw new ones.

**No clear pick, but the answer leaves one idea?** ("No screws, and the pin has teeth.") Say which one it is and go on to the draft; the user still approves that.

**"B, but…" is a pick with a condition.** Check first whether changing sizes can meet the condition at all. If not, say so and offer what does, such as another position, or go back to the ideas. When the user names the solution themselves ("make it heavy instead"), draw that as the draft; you need no new ideas.

**Go back to ideas when the principle is questioned.** "It will break", "too unstable" or "hard to use" about a draft means the idea may be wrong. Do not just make the same idea thicker: draw it again as A, next to real alternatives.

## 3. Create the job (after the pick)

`init-job` adds the brief and script to the folder that already holds your `draft/`:

```bash
<venv>/bin/3dps init-job <slug> --use-case <preset> --material <material-or-omit> --description "<one line>"
```

Default output: `./print-jobs/<slug>/` with `brief.json` and a parametric `part.py` template (override with `--out`). Slug must be a safe name (no path separators); existing jobs are **not overwritten** — `init-job` refuses if `brief.json`/`part.py` exist, and `--force` rewrites only `brief.json` while preserving an edited `part.py`. Edit `brief.json` so it reflects the user's answers; keep `assumptions` explicit. Unknown or misspelled fields are rejected; free-form notes go in `assumptions`. The saved brief records which fields were user-set so unset printer/nozzle/layer/material fields can follow the workshop config. Until the draft is approved, work only in the job's `draft/` folder: leave the `part.py` template alone and do not write `part.stl`.

## 4. Draft — one approval

Draw the picked idea with its real sizes, **in the position it is used**, then show the picture, the 3D view and a short spec in **one message**.

```python
# print-jobs/<slug>/draft/draft.py
from pathlib import Path
from threedps.draft import Mark, draw_draft
from threedps.helpers import *

wall, bottle = at(box(160, 5, 220), -80, -5, -30), at(cylinder(65, 200), 0, 40, 3)
part = at(tube(76, 70, 50) + cylinder(76, 3), 0, 40, 0) + at(box(50, 5, 70), -25, 0, 0)

print(draw_draft(
    Path(__file__).parent / "3dps-output", part,
    title="Bottle holder", front="+y",
    around={"bottle": bottle, "wall": wall},
    cut=("x", 0),                                 # through the spot that decides whether it works
    marks=[
        Mark((0, 7.5, 30), (0, 72.5, 30), "bottle", guess=True),
        Mark((0, 84, 0), (0, 84, 50), "cup height"),
        Mark((-60, 0, 0), (-60, 78, 0), "out from the wall", in_use=True),
    ],
))
```

- It writes `draft.jpg` (in use, cut open, four sides) and `draft.html`, a 3D view to turn, take apart and cut open, which needs no internet. Show both. For existing model files use `<venv>/bin/3dps preview draft.stl --with bottle=bottle.stl --cut x=20 --front +y`; with two to four files it compares them side by side, for example now and new.
- **Cut through the critical spot**: the hook in its slot, the clip on its rail, the screw in its hole. Check there that the part goes in, holds and comes out again. If the user does not want cut views, leave it out of their picture, but still draw and check it for yourself. `warnings` must be empty here too.
- **Mark the sizes that matter**, above all the one the user worried about. Set `in_use=True` when it reaches beyond the part, such as how far everything hangs down. Set `guess=True` on every size of the **user's things or surroundings** that you assumed; these appear in red. Your own design choices are not guesses.
- Include everything that shapes the part: real proportions, number of hooks or screws, direction, height. Leave out fine details and cut-outs, unless they are what the user is deciding on. Give plastic and time only as the rough values from `printing`, and no verdict; it stays labelled **DRAFT — NOT VERIFIED**. If the user set a limit ("not two spools"), give a rough upper bound and call it that.
- **Doubts about thin, steep or open shapes?** Check them for yourself on a scratch export in `draft/` with `3dps verify --no-slice`, before the user approves something that cannot be printed. The same goes for things that roll, slide or tip: work it out, and call the result a calculation.
- **`printing` must not be `hard`** for an approved idea. If it got worse since the idea, change the shape before you show it. Say in one line how each piece lies on the bed.
- Before sending, question the draft the way the user will: Is anything taller, thicker or wider than it needs to be? Is it stable with the real object in it, and where is the weight? Is there room for a hand? Is left and right correct as seen from the front? Can it be printed and used without fiddling?

**Write the shape as a `build()` function with named sizes.** After approval it moves into `part.py` and `draft.py` imports it from there, so that the picture and the print stay the same thing.

**When one fit decides everything** and the size is uncertain (a shaft, a rail, a snap), say in the draft that a small test piece with several sizes comes first, and build it together with the part.

**Short spec**, five to ten lines: what it does, outer size, fits, material, and what "done" means (for example the `3dps verify` result and a fit test). Mention use case, supports, quantity and budget only when they differ from one everyday part without supports. Put other assumptions in one line. Mention minimum material only when the part has wide, thin plates. State safety limits for a gated use. Then ask your questions about the guesses and say that an OK starts the final build.

If the user asks for changes, update the draft and show it again. **Do not write the final `part.py` or `part.stl` until the user approves the draft.**

**Answers that come with the OK** (a size, a material, "no side slots") go straight into the final build, without another round, as long as the look and the function stay. A material the user asks for is approved by asking; say what it changes, and refuse only what the checks fail. But if the answer **breaks how it works** (an opening at the front, and now it goes into a drawer), stop and show a changed draft first.

## 5. Design the final part

Only after the draft is approved, build the real parametric model. Keep the approved geometry and constraints from the draft; the notes below cover printability, use case and material saving.

Work in millimetres, Z up, print orientation, **seated at Z=0**. Declare key dimensions as named variables at the top of `part.py`; derive other sizes from them.

Rules of thumb (details and numbers in `references/design-rules.md` and `references/materials-and-use-cases.md`):
- **Floors from the use-case preset** (`3dps presets --json`): minimum wall thickness, perimeters, infill %, support policy, orientation priority. `dirty-workshop` = sturdy/impact-tolerant (≥1.6 mm walls / 3–4 perimeters, ≥25% infill, impact-friendly material like PETG/ASA, load along layers).
- **Supports**: avoid by design by default. Keep overhangs within the material limit (often 45° from vertical; PLA ~50°); use chamfers, teardrops for horizontal holes, split parts along hidden planes, or rotate. When a shape cannot print cleanly in any orientation, **suggest printing it as several pieces** to screw or glue together (see Splitting below). Never rely on supports unless the user allows them or confirms after you show the cost.
- **Strength follows layers**: FDM parts are weakest across Z. Orient so tension/impact runs in XY; add fillets/ribs at stress risers; avoid loading screw bosses/necks across layers. Geometry checks are heuristics — tell the user a physical load test is required for structural parts.
- **Bought hardware**: take hole sizes from `3dps hardware M3` or `3dps hardware 608`, or cut them with `screw_hole(part, "M3", x, y, use="clear"|"pilot"|"insert", head="top")` and `nut_pocket`. Ask for the measured size of bearings, magnets and inserts.
- **Fits**: default 0.2 mm per side clearance for sliding/removable fits; declare each fit in `clearances` with `designed_mm` and print a test coupon when uncertain. Never assume a joint's intent — it is declared by the user.
- **Large ABS/ASA/PA parts and all PC**: need an enclosure (`MAT-009`). Ask whether the printer has one and save it with `3dps setup preferences --enclosure yes|no`.
- **Material choice**: match environment (UV → ASA/PETG, not PLA in sun; heat → ABS/ASA/PA/PC; tough/rough → PETG/ASA; flex → TPU). Check `3dps presets --json`.
- **Material saving**: prefer shell + infill over solid blocks; avoid supports via geometry; keep walls at the use-case floor (not below); hollow/tray where appropriate; split oversized or overhang-heavy parts; use a small test coupon instead of reprinting the whole part blindly. Always show the trade-off ("saves X g/time, reduces Y") rather than silently weakening the part.
- **If `minimize_material` is true**: once the solid part is right, try symmetric cut-outs on wide, thin sections with `3dps lighten` (or `lighten_stl` in `part.py`) and the user's `cutout_shape`. Read "Geometric lightweighting" in `references/design-rules.md` first. In short: keep them out of load paths, holes, fits and visible faces; verify both the solid and the lightened part; keep the lightened one only if it really saves plastic or time without a worse verdict. `skeleton` is a heuristic rib network, not FEA, so loaded parts need a physical load test.
- **High-risk uses** (food, child, medical, mains, pressure, overhead, safety-critical): still model/verify geometry if asked, but do not claim safety; state certification limits. The safety gate is a ceiling that caps the verdict at CAUTION, never a passing grade.

Useful helpers (from `threedps.helpers`): `box`, `cylinder`, `tube`, `prism`, `hole`, `clearance_hole`, `teardrop_hole`, `screw_hole`, `nut_pocket`, `traced`, `tray`, `tray_lid`, `bracket_plate`, `l_bracket`, `at`, `seat`, `bounding_box_mm`, `export_part`, `export_assembled`, `check_export`. See `references/build123d-cookbook.md`.

### Parts that fit together

Whenever two printed parts, or a part and a bought one, have to fit, **measure the gap in the model** instead of trusting the number you meant to use:

1. Say in `brief.json` which parts form the joint and along which axis they go together: `{"name": "lid", "kind": "removable", "designed_mm": 0.25, "between": ["lid", "box"], "axis": "z"}`. For a shaft the axis is its own.
2. Besides the print files, let `part.py` export every part where it sits when assembled. Model bought parts as simple solids of their real size:
   ```python
   export_assembled({"box": box_shape, "lid": at(lid_shape, 0, 0, 30)}, Path(__file__).parent / "3dps-output" / "assembled")
   ```
3. Check them, with every movement that has to work: taking the lid off, opening the door, pushing the insert in.
   ```bash
   <venv>/bin/3dps fit 3dps-output/assembled/*.stl --brief brief.json --slide lid=z:20 --turn door=x:110@0,10,5
   ```

Fix every error in the source before you go on. A snap hook that has to bend is expected to hit on its way; check its bending instead (`references/design-rules.md`).

### Light and strong: real optimization

For a loaded part where weight or stiffness really matters (a bracket, an arm, a hook for several kilograms), the optional tool `topopt` calculates where material is needed from your loads. Offer it with its cost, never as the default: a plain bracket with a rib is usually good enough, cheaper to change and easier to print. It needs a separate installation, which the user must approve. Steps, limits and the input helper are in `references/strength-optimization.md`.

### Removing and hollowing material

Before exporting, go through every feature in `part.py` and name its purpose: load, fit, fastening, clearance, stiffness, printability or looks.
- **New design**: leave out anything without a purpose. Add no decorative or "just in case" features the user did not ask for.
- **Existing part**: list features with no evident purpose, with location and expected saving, and ask before removing them. Record confirmed purposes in `brief.assumptions`.
- **Thick areas**: use ribs, a pocket or a thinner section where nothing needs the bulk. Do not hollow by habit: a solid model already prints as walls plus sparse infill, and a cavity adds walls of its own. `3dps verify` reports `HOLLOW` when the net saving is worthwhile. Ask first, keep walls at the reported thickness, and keep solid material around screws, inserts and load paths.

Re-verify afterwards and report the grams saved.

### Splitting into pieces

Suggest a split when it removes supports, avoids a long sagging bridge, gives a visible face a better finish, lets each piece print in its strongest orientation, or makes an oversized part fit. `3dps verify` tests cuts and reports a worthwhile one as `SPLIT`; you may also propose one from the design itself.

Always ask first, because it adds assembly work and a seam. Offer **screws** (strong, can be reopened), **glue** (simple, permanent) or pieces that **slide or click** together (no tools, for light loads). Then, in `part.py`:
- cut on a hidden or natural edge and keep the joint out of the main load path;
- add alignment pins, plus screw holes if screwed (recipe in `references/build123d-cookbook.md`);
- export one STL per piece (`part_a.stl`, `part_b.stl`), each in its own print orientation, and verify them together with `3dps verify part_a.stl part_b.stl --brief brief.json`: this checks each piece and compares the budgets with their sum. Name a piece twice when it is printed twice; `3dps strength` takes all pieces the same way.

### Features shared by several parts

When parts share a feature (the same hook, clip or screw pattern), define it once in a module such as `print-jobs/shared_hooks.py` and import it in every `part.py`. After changing it, re-export and re-verify **every** part that uses it, and tell the user which ones changed. Two copies drift apart, and the outdated one gets printed.

### Editing existing work

Use the table above. A small change needs one approval of a short note ("what changes, what stays"). Anything larger also needs a **draft** of the changed form before you re-export the final STL; compare it with the current version side by side.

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

With parts that fit together, add `--assembled ./print-jobs/<slug>/3dps-output/assembled/*.stl` and the same `--slide` and `--turn`, so that the measured gaps and collisions count in the verdict.

This runs static checks + use-case/material rules + material-saving report and, when a slicer is configured, a headless slice for a **READY (sliced)** verdict. The printed summary is the report; read it even when the exit code is 1 (CAUTION), 2 (FAIL) or 3 (NEEDS SUPPORTS). Generated files stay in the git-ignored `3dps-output/` folder beside the part. **Do not write extra report, summary or notes files.**

The summary ends with `Can be improved (mode: ask|auto)`, following the user's setup choice:
- **ask**: show the list with expected savings and apply only what the user picks.
- **auto**: apply items tagged `auto` in `part.py` and re-verify, for at most 3 rounds; still ask about items tagged `ask user`.

**Strength is the user's choice.** Once the shape passes, run this and show the table with your recommendation:

```bash
<venv>/bin/3dps strength ./print-jobs/<slug>/part.stl --brief ./print-jobs/<slug>/brief.json
```

It slices the part at `light`, `normal` and `strong` and writes no files. Recommend the lightest one that suits the load, and say what it risks. Save the choice as `strength` in `brief.json` and verify again, so that `ready.3mf` has it. A choice below the use-case preset gives the warning `STR-001`: pass it on once with a simple load test, then respect the choice.

**`PRINT-001`** means the part passes the geometry checks but is likely to fail on the printer: thin free-standing sticks, or dozens of small islands per layer that leave strings. Change the design. Do not hand it over with a warning unless the user has decided to try it.

By verdict:
- **FAIL** → fix the CAD source and re-export until it clears. Small corrections that keep look and function, such as a steeper bevel, need no question, even when the item says `ask user`: that tag is about allowing supports or changing the design (or stop and ask the user if the fix needs a design/orientation/support decision they should make). Never mute checks to pass.
- **NEEDS SUPPORTS** → not finished, and no softer pass. Redesign first, as for a FAIL: bevel, other orientation, split. Only when that would cost look, function or strength, show the user the places, the grams of support and the alternative, and ask. Set `supports_allowed` to the answer and verify again.
- **CAUTION — TEST FIRST** → explain the warnings; to test one critical fit, prefer a **small test piece cut from the real part** (the hook, the clip, the rim) over the general coupon, and say in one sentence what it is for. Recipes for that and for a row of test rings are in the cookbook. If the coupon is recommended for calibration, generate one (`3dps coupon`, written to `./3dps-output/`) and count its material/time (when slicing is available, requesting `coupon_requested: true` slices the coupon and includes it in whole-job totals). Approved supports stay at CAUTION (`SUP-001`) until a clean slice contains them.
- **PASS (static)** / **READY (sliced)** → report the verdict honestly (sliced beats static; static never proves fit/strength; READY requires validated presets, clean G-code readback, reported grams/time and whole-job budgets within limits).
- If the material budget is exceeded, use whole-job totals (quantity × per-copy + coupon, sliced when available; otherwise heuristic) and apply savings tips without going below the use-case floors; never suggest lowering infill below the preset floor — show the trade-off and ask the user which constraint to relax.

## 8. Hand off

First draw the finished part with the stand-ins and marks of the draft: `draw_draft(..., final=True)` writes `final.jpg` and `final.html`. Its `warnings` also show whether the real part still fits around everything.

Then write a **short** message in this order, and leave out what does not apply:
1. The verdict in plain words, and the file to print: `ready.3mf` when sliced, otherwise `part.stl` with the settings to use. Offer to open it in the slicer. Open only the current file, never one from `draft/`, and say when an open window still shows an older version.
2. The finished picture, shown as in "Showing pictures".
3. **What to do next, in order**: the test piece, the print, then a load test. As a rule of thumb, hang or place about three times the real weight for a day, with nobody underneath.
4. The strength table, which level the file uses, and your recommendation.
5. At most two improvements that are worth it, with saving and drawback. For a revision, say what changed and what it saved, and show `changes.jpg`.
6. What is assumed or unproven, in one line, and one question, such as what does not fit after the first print. Use the answer for the next version.

**When the user tells you how a print came out, log it**, in this or any later conversation, also when it went well. Ask at most one short question for what is missing, and never for fields they did not bring up.

```bash
<venv>/bin/3dps log add part.stl --result success --fit lid=good
<venv>/bin/3dps log add part.stl --result fail --problem warping --notes "left corner"
<venv>/bin/3dps log add part.stl --result success --solved warping --fix "8 mm brim"
```

`--fit` takes the names from the brief with `good`, `tight` or `loose`. Say in one sentence what was learned. After a failure change **one** thing at a time; otherwise nobody knows what helped. The log stays on this computer.

**If someone else prints it**, add a short message to forward: which file first, material, layer height, walls, infill, supports, and how to choose between variants.
