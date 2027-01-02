# build123d helper cookbook

Use the shared venv (`<venv>/bin/python`). All helpers are in `threedps.helpers`; dimensions are mm; Z is up. `part.py` lives in the job folder and exports `part.stl` sitting on Z=0.

## Minimal script

```python
from pathlib import Path
from threedps.helpers import *

LENGTH, WIDTH, HEIGHT = 40.0, 25.0, 12.0
HOLE_D = 3.4

def build():
    body = box(LENGTH, WIDTH, HEIGHT)          # bottom on Z=0, min corner at XY origin
    body = hole(body, HOLE_D, LENGTH / 2, WIDTH / 2)
    return body

if __name__ == "__main__":
    out = Path(__file__).with_name("part.stl")
    export_part(build(), out)                   # seats on Z=0, writes STL
    print(check_export(out))
```

Run `<venv>/bin/python part.py`, then `<venv>/bin/3dps verify part.stl --brief brief.json`.

## Ideas and drafts

`threedps.draft` draws build123d solids, trimesh meshes or model files directly, so rough ideas need no export.

| Call | Writes |
| --- | --- |
| `draw_ideas(folder, [Idea(name, part, note="", around={}, bought={}, cut=None), ...], title, front="-y", view="above", color=None, colors={})` | `ideas.jpg`: 2 to 4 ideas side by side at one scale, alone, in use and cut open |
| `draw_draft(folder, part, title, around={}, bought={}, cut=("x", 20), marks=[...], front="-y", view="above", color=None, colors={}, final=False, view_3d=True)` | `draft.jpg` and `draft.html` (3D view), or `final.jpg` and `final.html` with `final=True` |
| `Mark(start, end, text="", guess=False, in_use=False)` | A measured line; the length is added for you, and guesses are red. `in_use=True` draws it in the "in use" picture |

Both functions return the paths they wrote, `warnings` about things drawn inside each other, and `printing`: how hard each idea is to print, with reasons, pieces, grams and hours. `Rot` from build123d turns a shape: `Rot(90, 0, 0) * shape` points its top at the user (-Y), `Rot(0, 90, 0) * shape` points it to the right (+X).

- `part` can be a mapping of named pieces, such as `{"box": ..., "lid": ...}`; each gets its own shade, and the 3D view can hide it.
- `color` is the colour the part will be printed in, and `colors` sets single things or pieces by name: `color="red", colors={"wheels": "black", "plant": "green"}`.
- `bought` are things to buy that belong to the solution. Names keep their colour across all ideas and appear in the legend.

- `around` maps names to rough stand-ins for what the part is used with: a cylinder for a bottle, a box for a wall or table. Place them where they really sit; they are never printed.
- `front` is the side the user looks at: `-y`, `+y`, `-x` or `+x`. A wall holder with the wall at Y=0 has its front at `+y`.
- `view="below"` looks up from underneath, for parts under a desk, shelf or ceiling; `"top"` and `"straight"` suit flat things such as signs and cutters.
- `cut` slices everything open at that position. Choose the spot that decides whether the part works. Marks appear in the cut, otherwise in the first view, so give them the same position along that axis.

## Helper reference

| Helper | Effect |
| --- | --- |
| `box(lx, ly, lz, centered_xy=False)` | Rectangular solid, bottom at Z=0 |
| `cylinder(d, h, centered_xy=True)` | Vertical cylinder, bottom at Z=0 |
| `tube(outer_d, inner_d, h)` | Hollow cylinder |
| `prism(outline, length, axis="x")` | Side profile pulled out along an axis, for ramps, hooks, brackets and clips. The outline is (y, z), (x, z) or (x, y) for axis x, y or z and keeps its coordinates |
| `vase(radius, height, wall=2, floor=2, inside=None)` | Free-form pot, shade or cup; `radius(angle_deg, z)` gives the outer radius. `inside=70` keeps a round bore |
| `fit_gauge([cutter, ...], height=8, wall=4)` | Row of test rings, one per hole shape; ring n has n notches |
| `turned([(radius, height), ...])` | Shape turned on a lathe around Z: wheels, knobs, cones, bowls |
| `flat(polygon, height)` | Flat artwork with holes from a shapely polygon: cutters, stamps, stencils, signs. `polygon.buffer(0.8)` makes an outline wider, `shapely.affinity.scale(polygon, -1, 1)` mirrors it |
| `cable([(x, y, z), ...], d, bend=None)` | Bent cable, hose or wire, mostly as a stand-in |
| `as_mesh(shape)` | Turns any shape into a trimesh mesh |
| `hole(part, d, x, y, depth=None, z=None)` | Vertical hole: `z=None, depth=None` through all; `z=None, depth=D` blind from bottom; `z=Z, depth=None` through from Z upward; `z=Z, depth=D` blind from Z upward. Rejects non-positive sizes. |
| `clearance_hole(part, nominal_mm, x, y, clearance_mm=0.2)` | Through-hole sized nominal + 2·clearance |
| `screw_hole(part, "M3", x, y, use="clear", depth=None, z=None, head=None)` | Hole for a metric screw: `clear` lets it pass, `pilot` lets it cut into the plastic, `insert` takes a heat-set insert; `head="top"` or `"bottom"` sinks a socket head |
| `nut_pocket(part, "M3", x, y, z=…)` | Six-sided pocket for a nut, from height `z` upward |
| `traced("x.outline.json", gap=0.5)` | Outline traced from a photo as a shapely polygon, for `flat` |
| `export_assembled({"box": a, "lid": b}, folder)` | One STL per part in its assembled position, for `3dps fit` |
| `teardrop_hole(part, d, x, y, z=None, axis="y", length=None)` | Horizontal teardrop (45° roof on +Z) along X or Y; `x,y` locate the axis in plan, `z` its height |
| `tray(inner_x, inner_y, inner_z, wall=2, floor=1.5, lip=0)` | Open-top box, outer bottom Z=0; a `lip>0` fuses into one watertight solid |
| `tray_lid(inner_x, inner_y, wall=2, thickness=2, clearance=0.25, lip_height=3, tray_wall=2)` | Print-oriented slip lid; flip after printing to fit `tray()` |
| `bracket_plate(length, width, thickness, hole_d=3.4, holes=None)` | Flat plate with corner holes |
| `l_bracket(length, height, width, thickness, hole_d=3.4, two_holes=True)` | L-bracket, printed base-down without supports: one or two round holes in the base, one teardrop hole in the upright |
| `at(shape, x, y, z)` | Translate shape |
| `seat(shape)` | Drop lowest point to Z=0, XY min to 0 |
| `bounding_box_mm(shape)` | min/max/size dict |
| `export_part(shape, path, fmt=None, do_seat=True)` | Export STL/STEP; STL seated Z=0 by default |
| `check_export(path)` | Size, volume, number of pieces, bed contact and overhang of an exported STL |

You can import anything from `build123d` directly too (`from build123d import Axis, fillet, chamfer, Pos, Rot, Plane, ...`). Four-decimal precision: build123d is a real OCCT B-rep kernel, so booleans/fillets are exact; export tessellates to STL.

## Free-form shapes

`vase` returns a mesh, so pleats, twists, waves and bulges are one formula:

```python
from math import cos, radians, sin
from threedps.helpers import *

def outline(angle, z):                                   # degrees, mm
    belly = 45 + 9 * sin(radians(2 * z))                 # 90 mm high
    return belly + 2.5 * cos(radians(12 * angle + 3 * z))    # 12 pleats that lean as they rise

pot = vase(outline, 90, wall=2.4, floor=3)
foot = at(as_mesh(cylinder(60, 6)), 0, 0, 0)
export_part(pot.union(foot), "part.stl")
```

- Join meshes with `a.union(b)` and cut with `a.difference(b)`. Do not use `+`, which only puts them in one file. Turn build123d shapes into meshes first with `as_mesh`.
- Keep the change of radius per mm of height below 1 (45°), so that it prints without supports; here it is about 0.4.
- Openings cost much more than they seem: keep struts at 4 mm or more, give openings a pointed top, and print panels lying flat where you can. Check with `3dps preview part.stl`, which names the risks.

## Text

```python
from build123d import FontStyle, Rot, Text, extrude

label = extrude(Text("Left", font_size=10, font_style=FontStyle.BOLD), amount=2)   # centred on X and Y
top = box(60, 30, 6) - at(label, 30, 15, 6 - 0.6)                 # 0.6 mm deep in the top face
front = box(60, 6, 30) - at(Rot(90, 0, 0) * label, 30, 0.6, 15)   # 0.6 mm deep, readable from -Y
```

## Test pieces

```python
# A slice of the real part: only the region that has to fit
export_part(build() & at(box(60, 40, 12), 0, 0, 30), "test/test_fit.stl")

# Which hole size fits? Ring 1 has one notch, ring 2 has two, and so on
export_part(fit_gauge([cylinder(d, 20) for d in (5.8, 5.9, 6.0, 6.1)]), "test/rings.stl")
```

Keep them in the job's `test/` folder and check them with `3dps verify test/test_fit.stl --use-case decorative --material <same>`: they carry nothing, and the brief of the real part would not match. Print them with the same filament and settings as the part.

## Assemblies / multiple parts

- One function/module per part; export separate STLs per part (`export_part` each). Keep assembly transforms separate for reference; STL files should contain one part each (unless intentional print-in-place).
- For mating parts, make the pocket slightly larger than the mating solid using `clearance` variables; add an `eps = 0.01` overlap for booleans so coplanar faces don't create non-manifold results.

### Split a part and add pin holes

```python
from build123d import Keep, Plane, split

CUT = 12.0                     # height of the joint
PIN_D, PIN_DEPTH = 4.0, 6.0    # print pins separately, lying flat
CLEARANCE = 0.1                # per side

low = split(body, bisect_by=Plane.XY.offset(CUT), keep=Keep.BOTTOM)
high = split(body, bisect_by=Plane.XY.offset(CUT), keep=Keep.TOP)
for x, y in PIN_POSITIONS:     # asymmetric, so it fits only one way
    low = hole(low, PIN_D + 2 * CLEARANCE, x, y, z=CUT - PIN_DEPTH)
    high = hole(high, PIN_D + 2 * CLEARANCE, x, y, z=CUT, depth=PIN_DEPTH)

export_part(low, "part_a.stl")
export_part(high, "part_b.stl")   # rotate first if another side should face the bed
```

For screws, use a through `clearance_hole` in one piece and an insert or pilot `hole` in the other at the same x, y. Use `Plane.XZ` or `Plane.YZ` for vertical cuts.

## Optional lightweighting from `part.py`

When the brief has `minimize_material: true`, keep the parametric solid as the baseline and reproduce the cut-out step in the script:

```python
from pathlib import Path
from threedps.helpers import *
from threedps.lightweight import lighten_stl

# ... build() returns the sturdy base solid ...
if __name__ == "__main__":
    here = Path(__file__).parent
    base = here / "base.stl"
    out = here / "part.stl"
    export_part(build(), base)                       # baseline for comparison
    info = lighten_stl(
        base, out,
        shape="organic",          # organic | hexagon | circle | square (from brief.cutout_shape)
        symmetry="auto",          # mirror pattern across symmetric centre axes when possible
        style="auto",             # cells <=35% target; skeleton >35% (organic rib network)
        target_reduction=0.20,    # cells: ~0.20; skeleton for large reductions: ~0.50
        max_reduction=0.30,      # cells: 0.30; skeleton: 0.65 (up to 0.75 with consent)
        strut_mm=2.8,             # skeleton: >=2.8 mm; keep sturdy
        margin_mm=3.0,
        cell_mm=12.0,             # skeleton default 16 mm
        perimeters=3,             # print settings of the use case, for the net-saving check
        infill_pct=15,
    )
    print(info["removed_fraction"], info["cutouts_applied"], info["symmetry_axes"])
```

Or from the shell: `<venv>/bin/3dps lighten base.stl -o light.stl --brief brief.json --shape organic --symmetry auto` (use-case-derived sturdy defaults when `--brief` is passed). For a much lighter, topology-like organic rib network, add `--style skeleton --target-reduction 0.50 --cell-mm 16` (heuristic only — not FEA topology optimization; verify baseline + lightened and load-test structural parts). It writes the solid part unchanged when it estimates less than 10% plastic saved, which is usual for thick parts; in `part.py`, pass the use case's `perimeters` and `infill_pct` so the estimate matches. Verify **both** `base.stl` and `part.stl`; keep the lightened version only if material/time improves without lowering the verdict. The helper cuts only watertight solids, preserves a solid border/struts, refuses to overwrite the input and keeps Z cut-outs support-free by default. It does not understand semantic keep-outs (fits, bosses, threads) — inspect and reduce cut-outs where needed.


## Common patterns

```python
# Clearance hole + counterbore (screw head sits below top)
body = clearance_hole(body, 3.0, x, y, clearance_mm=0.2)
body = hole(body, 6.4, x, y, depth=2.5, z=HEIGHT - 2.5)

# Horizontal hole through a wall, self-supporting roof
body = teardrop_hole(body, 6.0, x=LENGTH / 2, y=WIDTH / 2, z=HEIGHT / 2, axis="x")

# Rounded corners / chamfer using build123d directly on selected edges
from build123d import Axis, fillet, chamfer
# Example: fillet the vertical corner edges of a box
vertical = body.edges().filter_by(Axis.Z)
body = fillet(vertical, radius=3.0)   # keep radius < half the smallest side
# Or chamfer selected edges (e.g. 0.6 mm to avoid elephant's foot / sharp edges)
body = chamfer(body.edges().filter_by(Axis.Z), length=0.6)
```

## Pitfalls

- `extrude` of your own outline follows its drawing direction: a clockwise one goes down, without any error. Use `prism`, or pass `dir=(0, 0, 1)`.
- `hole()` cutter is vertical (Z). For a hole along X/Y use `teardrop_hole` or construct a rotated cylinder with build123d and subtract it; ensure the cutter protrudes past both faces by ≥0.2 mm.
- Two solids sharing exactly one face can produce non-manifold results: overlap them by `eps` (e.g. `0.01–0.2 mm`) before adding/subtracting.
- Thin features below the use-case floor will be flagged by verify; use the preset floors instead of guessing.
- Don't leave floating parts: every body needs a path/contact to the bed unless supported.
- Export STL in print orientation, seated at Z=0; `export_part` does this. An explicit `fmt` must agree with the file suffix (`export_part(p, "x.stl", fmt="step")` raises). Check `check_export(out)["watertight"]` and extents against intent before verifying.
- Helper functions reject non-positive/non-finite dimensions, `tube` with inner ≥ outer, bracket holes outside the plate, and `l_bracket` holes that do not fit; `mesh_ops` refuses overwriting input files, non-positive/NaN scales, out-of-range orientation indices and empty booleans.
- Large `$fn`/tessellation isn't a knob here; build123d exports smooth curved surfaces by default. Huge models with >500k triangles are slow in printlint — keep parts reasonably coarse (default STL export is fine).
- Don't edit the mesh to pass verify; change the parametric source and re-export.
