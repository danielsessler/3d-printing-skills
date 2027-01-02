# Design rules for printable FDM parts

Use-case presets set the floors; these are the reasons and practical techniques. All numbers are millimetres and desktop-FDM heuristics — prefer the material datasheet and the user's calibration.

## Orientation and strength

- Print layers stack in **Z**; the bond between layers is the weakest direction. Parts split or delaminate along layer lines before the plastic itself fails.
- Put **tensile, bending and impact loads in XY** (in-plane) whenever possible. Avoid hanging loads across Z, and avoid thin necks loaded in Z (printlint flags narrow Z-loaded necks).
- A bracket's upright is strongest if printed lying on its side (layers running along the arm), trading surface finish/bed contact against strength. Show the trade-off when orientation matters.
- Add **fillets/ribs** at inside corners and stress risers; sharp internal corners concentrate stress. Reinforce screw bosses with ribs; avoid relying on a single perimeter around a hole.
- Geometry rules are heuristics — structural parts need a physical load test before trusting them. Say so.

## Shapes an FDM printer likes

Beauty and easy printing go together when the shape comes from what the nozzle does well.

| Works well | Instead of |
| --- | --- |
| Closed walls that twist, swell, pleat or wave (`vase`), leaning less than 45° | Lace, lattices and woven strands |
| Facets, steps and visible layer lines used on purpose | Many thin spikes, petals or leaves |
| Flat panels with cut-outs, printed lying down, then slotted or screwed together | The same openwork standing upright |
| Few large openings with pointed or arched tops and bridges between them of 4 mm or more | Many small holes with 1–2 mm between them |
| Relief up to 1–2 mm deep on a closed wall | Free-standing details |
| Bars as thick as a tenth of their height, tied together every 30 mm, or bought rods | Cages of thin upright bars |
| One to five pieces with a large flat side on the bed | Dozens of small pieces to put together |
| Translucent walls of 0.8–1.2 mm, where thickness draws the pattern in the light | Holes that let the light through |
| A second colour by changing the filament at one height | Small inlays in many colours |

Warning signs: more than about 12 separate small islands in one layer, sticks more than ten times as tall as they are thick, a foot smaller than a stamp under a tall part, more than 24 hours of printing. Petals, feathers and leaves work as overlapping relief on a closed body, or as single flat pieces of at least 2 mm.

## Long spans and constant load

- Plastic **creeps**: under a constant load it keeps sagging for months. Expect two to four times the first deflection (heuristic; worst for PLA in warm rooms and for thin plates).
- Estimate a beam or plate resting on both ends with the load in the middle as `F·L³ / (48·E·I)`, with `E` about 2000–3000 MPa for solid PLA, less for PETG and much less for sparse infill. Aim for well below 1 mm at first.
- Height helps most: a rib twice as high is eight times as stiff. Use deep ribs or a folded edge along the span instead of a thicker plate, and put joints away from the middle.
- Above roughly 200–300 mm a wooden board, metal tube or extra leg is usually lighter, stiffer and cheaper. Offer it as `bought`, and say honestly what an all-printed version costs.

## Held by weight, clips and furniture

All values are heuristics; say "calculated", and test with the real thing.
- **Held by weight**: it slides when the pull passes `weight × friction`. Count on 0.2 for felt and 0.5 for rubber on wood, and aim for twice the pull. Plastic is too light, so plan a closed chamber for a filling: loose nuts or coins about 4 g/cm³, sand 1.5 g/cm³.
- **Snap arms**: bending strain is about `1.5 × thickness × travel ÷ length²`. For repeated use stay below 1% with PLA, 2% with PETG and 3% with ABS, ASA or PA. Too much? Make the arm longer, not thinner. Print it so that the layers run along the arm.
- **Surfaces**: rubber and some glues can stain lacquered or waxed wood. Use wool felt on furniture, stuck to the printed part, and ask before gluing anything to rented or borrowed things.

## Hanging things on a wall

- Ask what the wall is made of. Plasterboard needs cavity anchors rated for the load, or screws into a stud; brick and concrete need plugs. The anchor, not the print, is often the weakest point.
- Use at least two screws, with one near the top: a weight that sits far from the wall pulls on the upper screws with about `weight × distance from wall ÷ height between the upper screw and the lower edge`.
- Give screw heads a flat seat with at least 4 mm of material under them, and leave room for the screwdriver.

## Supports and overhangs

- Overhang angle is measured from vertical: 0° = vertical wall, 45° = typical safe limit, 90° = horizontal ceiling. Default limits: ~45° (PETG/ASA/ABS/TPU), ~50° (PLA); use calibrated `max_overhang_deg` if present.
- Avoid supports unless the user allows them (supports cost material/time and leave marks):
  - rotate the part so the overhang becomes a wall or a supported face;
  - add **chamfers** (45° underside) or a **teardrop profile** for horizontal holes (`teardrop_hole` helper; roof on +Z);
  - split along a hidden plane and glue/screw/join (design alignment features, e.g. pins/pockets with 0.2–0.3 mm clearance);
  - redesign cantilevers as sloped/arched forms (≤45°) or add gussets.
- **Engraved lines and text on the bed side**: keep grooves narrower than about 2 mm or give them a V shape; on a V-shaped or narrow groove no supports are needed.
- **Text**: bold, without serifs, at least 6 mm high and 0.6 mm deep or raised. On the side of a part 0.6–0.8 mm deep also prints without supports. For anything smaller use notches or dots.
- **Bridges** (horizontal spans between two supports) can print without support for short spans (~10–20 mm depending on cooling/material); keep spans short, add a mid-support feature, or allow supports. Long ceilings sag.
- Overhangs start at the first layer above the bed; a small 45° chamfer on the bottom edge also helps first-layer elephants-foot and removal.

## Walls, infill, material saving

- Minimum wall thickness must be ≥ nozzle diameter (impossible below that) and above the use-case floor (see materials/use-cases table). Thin walls fail the use case even when the printer can form them. Floors and flat plates are checked too: below the wall minimum warns, below half of it fails.
- Slicer walls (perimeters) build the skin; infill supports top surfaces. **Shell + infill beats a solid block** for material saving; only make solid where load paths or top surfaces need it.
- `dirty-workshop` (rough/abusive): ≥1.6 mm walls, 3–4 perimeters, ≥25% infill, impact-tolerant material (PETG/ASA class), sturdy orientation, fillets. Don't shave below these to save material.
- `mechanical-load`: ≥1.8 mm walls, 4 perimeters, ≥30% infill, load along XY. Only for parts that carry several kilograms or work against force; an everyday wall holder is `household`.
- `decorative`: can use 0.8 mm walls / 2 perimeters / 10% infill and low material priority.
- Savings levers, in order of preference: eliminate supports by geometry/orientation → reduce over-travel/height → reduce perimeters toward the use-case minimum only when `efficiency_priority` is `material`/`time` → hollow/tray/split → coupon instead of full reprints. The preset `infill_pct` **is** the use-case floor; never suggest lowering infill below it (verify no longer emits below-floor infill tips). **Never silently go below the strength floor**; present each trade-off. The user may choose less with `strength`.
- Heuristic mass in `3dps` estimates shell+infill from mesh volume/surface area and supports from non-bridge overhang footprint; whole-job totals multiply by `quantity` and add the coupon (sliced actual when available, else heuristic of the actual coupon geometry without supports). Slice with real presets for measured grams/time; unmeasured budgets cap at CAUTION.
- Bridges are classified separately from cantilevers: a horizontal underside held by walls at both ends everywhere is a bridge (warning only above ~20 mm); a cap around a post and one-sided or unsupported ceilings are overhangs requiring supports. Exact 45° chamfers pass with a 0.5° tolerance.

### Hollowing without supports

- Best: a pocket open at the top in print orientation, or open on a hidden side that sits on the bed with a roof the printer can bridge (≤ ~20 mm).
- Closed cavities need a sloped or arched roof (≤45° from vertical). They cannot be cleaned or inspected and can trap moisture, so avoid them for food, wet and outdoor use.
- Replace lost stiffness with a few ribs at the wall thickness, running along the load.
- Cutting a window through a plate saves plastic only if it removes more infill and skin than its new edge walls add. Small lightening holes usually cost material. Compare grams before and after.

## Geometric lightweighting (when `minimize_material` is true)

When the user asks for minimum material, try **cellular cut-outs** in wide, thin sections — but bias toward stability ("sturdier rather than barely strong"):

- Ask the user for the cut-out shape: **organic (Voronoi)**, **hexagonal**, **circle** or **square**; default recommendation is organic/Voronoi. Record it in `brief.cutout_shape`; `3dps lighten --brief brief.json` reads it automatically (override with `--shape`).
- Patterns are mirrored across the footprint's centre axes when the footprint is symmetric (`--symmetry auto`, default); keep symmetry when possible, including when selecting a subset of cells.
- **Default safe settings** (derived from the brief with `3dps lighten ... --brief`):
  - `dirty-workshop`, `mechanical-load`, `outdoor`, `child-toy`, `food-contact`: target volume removal ~20%, hard cap 30%, strut ≥ max(2.4 mm, 1.5× min wall), border margin ≥ max(2.5 mm, 2× min wall).
  - other use cases: target ~25%, hard cap 35%, same strut/margin floors.
  - Axis Z by default: vertical through-holes are support-free for FDM and keep print orientation. X/Y cut-outs are available but can add overhangs/bridging — verify before choosing them.
- Never cut through load paths, screw bosses/fasteners, mating or sealing faces, threads, bearing/magnet pockets, cosmetic faces, thin walls or functional surfaces. Keep the solid border and generous struts; in doubt reduce the target or keep the baseline. The tool cannot know semantic features, so inspect placement (preview) and verify.
- Slicers do not have a Voronoi infill pattern; gyroid is the closest isotropic sparse infill and still applies underneath the geometry cut-outs. Do not change preset infill below its floor.
- **Two styles**: `cells` (isolated holes, default for targets up to ~35%) and `skeleton` (all cells opened, leaving an organic rib network + solid border; auto-selected above 35% target). Skeleton is the right look for large volume reductions — analogous in spirit to topology-optimised mounts such as Syncros INSPIR3D — with defaults: `organic` shape, larger cells (~16 mm), struts ≥2.8 mm (more for sturdy use cases), border ≥3 mm, target ~50%, hard cap 65% (up to 75% only with explicit user consent). **It is a heuristic rib network, not FEA/load-case topology optimization**: real topology optimisation needs load cases, fixtures and an FEA solver. Keep anchors/bosses/load paths solid and physically load-test structural parts; do not claim Inspir3D-equivalent strength.
- **When it saves plastic**: an opening removes sparse infill and skin but adds full-density walls. Sliced 80×80 mm PETG plates with household settings: `skeleton` cut 3 mm from 14.9 to 9.7 g and 5 mm from 18.0 to 15.1 g, but raised 10 mm from 25.5 to 28.5 g and 20 mm from 40.6 to 56.2 g. As a guide, `cells` pays off up to about 3 mm thick and `skeleton` up to about 5 mm (about 10 mm at 30% infill); use a pocket, ribs or a thinner section for thicker parts. Reduction percentages are solid volume, not filament. `cells` helped only at 3 mm, and print time often rose. `lighten` keeps the solid part unless it estimates at least 10% less plastic; `--allow-no-saving` overrides this for looks.
- `3dps lighten` refuses to overwrite the input and returns removed fraction/cutout counts/symmetry info, style used and adjusted strut if cap-limited. **Always verify baseline and lightened STLs**; keep the lightened part only if material/time genuinely drops without lowering the verdict or introducing thin-wall/overhang problems. Otherwise keep the sturdier baseline or fewer cut-outs / different style.


## Holes, fits and fasteners

- Holes near the bed print slightly small/oval; add a small chamfer/counterbore. Vertical holes print roundest; horizontal holes in FDM sag/ovalise — use teardrops or print vertical where precision matters.
- For FDM, hole diameters tend to come out undersized by ~0.1–0.4 mm depending on printer/material; calibrate with the coupon.
- Per-side clearance defaults (heuristic, desktop FDM, 0.4 mm nozzle):
  - press: −0.10–0.05 (negative = the part overlaps and is squeezed in)
  - snug: 0.05–0.15
  - removable: 0.15–0.30
  - sliding: 0.20–0.40
  - rotating: 0.25–0.50
  - loose: 0.40 and more, for things dropped in with play on purpose
- **PETG** usually needs about 0.05 mm more per side than these values, **TPU** about 0.1 mm more.
- **Hardware** (`3dps hardware` has the full table; `screw_hole` and `nut_pocket` use it; starting values for a 0.4 mm nozzle):

  | | M2 | M2.5 | M3 | M4 | M5 | M6 |
  | --- | --- | --- | --- | --- | --- | --- |
  | Screw passes through | 2.4 | 2.9 | 3.4 | 4.5 | 5.5 | 6.6 |
  | Screw cuts into the plastic | 1.8 | 2.3 | 2.7 | 3.5 | 4.5 | 5.4 |
  | Counterbore for a socket head | 4.4 | 5.4 | 6.5 | 8.2 | 10 | 11.5 |
  | Heat-set insert (common type) | 3.2 | – | 4.0 | 5.7 | 6.5 | – |

  Add 0.2 mm to a pilot hole that is printed lying down. Let the screw grip at least twice its diameter, with 1.6 mm of wall around it. Make insert holes 1 mm deeper than the insert; other insert types need the hole from their datasheet.
- **Bearings and magnets**: measure the real one first. Bearing seat: measured diameter + 0.2 mm to push it in by hand, + 0.4 mm to take it out again. Magnet: + 0.2 mm and 0.1 mm deeper, in PETG + 0.3 mm. Both are diameters; confirm with a test ring.
- **Vertical holes under 3 mm** print clearly smaller: add 0.2 mm, and 0.4 mm up to 2 mm, or drill them.
- **Shafts for knobs and wheels**: ask for a photo of the end. Common ones are 6 mm with a flat side, 6 mm with teeth and a slit, and 6.35 mm (1/4 inch). A ruler cannot tell 6 from 6.35 mm. For teeth, use a plain round hole about 0.1–0.2 mm smaller than the tips and let them bite. Always print a test ring with several hole sizes first.
- Declare every intended fit in `brief.clearances` with `kind` and `designed_mm` (the modelled per-side gap; add `measured_mm` after measuring a print); if you don't know the printer's real clearance, recommend a test coupon instead of guessing.
- **Print-in-place / multiple bodies**: every body must touch the bed; leave ≥0.2–0.4 mm clearance between mating faces; declare `bodies` in the brief; verify checks clearance only if declared.

## Short contact with food

No home print is food-safe, so say that once. For cookie cutters and similar tools that touch raw dough for seconds, it helps to:
- use fresh PLA or PETG without additives, a smooth shape without narrow corners, and no glue in the contact area;
- wash by hand in lukewarm water right after use, never in the dishwasher, and throw it away when it is scratched or discoloured;
- keep it away from hot food, drinks and anything that stays in contact for longer.

Cutters: blade about 0.8 mm (two lines) and at least 7 mm deeper than the dough, a wide rim to press on, stamp lines 1–1.5 mm wide and 2–3 mm high, 0.8 mm gap between stamp and cutter (heuristics).

## Things for small children

Numbers from the toy safety rules (16 CFR 1501, EN 71-1, ASTM F963). Meeting them does not make a print a certified toy.
- **Choking**, under 3 years: nothing that fits completely into a cylinder 31.7 mm wide and 57.1 mm deep, also not a piece that breaks off or a screw that comes loose. Make loose pieces larger than that in at least two directions.
- **Fingers**: gaps between moving parts either below 5 mm or above 13 mm.
- No sharp edges or points: round them by at least 2 mm. No magnets, button cells or long cords.
- Prefer one thick piece over glued ones, and lay the layers so that wheels, ears and handles cannot snap off. Suggest pulling, twisting and dropping it hard before giving it away, and checking it for cracks now and then.

## Printed in place

- Moving parts that come off the printer assembled need a gap of 0.3–0.5 mm on every side, and every piece must stand on the bed by itself.
- Give the gap no flat ceiling: shape axles and hinges as 45° cones, so that they print without supports and cannot fall out. A wheel pair can be one hourglass-shaped piece inside the body (`turned`).
- Check the print position, not only the position in use: a car with such wheels prints lying on its side.
- Declare the number of pieces as `bodies` and the gap as `rotating` or `sliding`. Print a small test with one joint first: if it is stuck, widen the gap by 0.1 mm.

## Assembly and motion

- Declare moving parts and intended motion range; verify with a physical prototype/coupon when motion is critical.
- Provide screw access and insertion paths; avoid captive parts that cannot be assembled.
- Avoid support material inside joints, threads or moving surfaces.

## Splitting a part and joining it

- Good cut planes: hidden faces, natural edges, a change in cross-section. Put the cut face on the bed so both joint faces are flat.
- **Screws**: for loaded or serviceable joints. Clearance hole in one piece (M3 → 3.4 mm); a heat-set insert (hole per insert datasheet), captive nut or self-tapping pilot hole in the other. Use at least two screws so the pieces cannot rotate, and leave ≥2 walls of material around each hole.
- **Glue**: for unloaded or decorative joints with a large flat contact area. Cyanoacrylate or epoxy suits PLA/PETG; ABS/ASA can be solvent-welded; PA and TPU bond poorly, so prefer screws. Scuff both faces first.
- **Alignment**: two pins, placed asymmetrically so the part fits only one way. Separately printed pins lie flat and are stronger than pins printed upright. Start at 0.1–0.2 mm clearance per side and confirm with a coupon.
- Keep tension and peel off the joint; let shear go through pins or screws. A joint needs a physical load test like any other structural feature.
- Splitting adds walls at the cut plus pins, so it can use more plastic when few supports were needed. Verify the pieces in one command to compare the summed grams.

## Material and environment

- Outdoor/UV: ASA best, PETG acceptable for milder exposure, **avoid PLA** (embrittles/softens in sun/heat).
- Heat: PLA softens ~50–60 °C, PETG ~65–80 °C, ABS/ASA ~85–105 °C, PA ~90–120 °C, PC ~110–130 °C. Keep margin; test at temperature for safety-relevant heat use.
- Wet/chemical: PETG/PA/PP class; check chemical compatibility.
- Rough/impact: PETG/ASA/PA; avoid brittle PLA.
- Flexible: TPU; thin walls + low infill = softer; thicker = firmer.
- Food/child/medical/mains/pressure/overhead/safety-critical: not certifiable by this workflow; require certified material/process/professional testing.

## Safety gate

Always state limits for high-risk uses; never call a print "safe" or "certified". The verify report caps at `CAUTION — TEST FIRST` and marks the gate.
