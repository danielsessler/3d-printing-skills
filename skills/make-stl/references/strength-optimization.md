# Topology optimization for loaded parts (optional)

[`topopt`](https://github.com/chartergroup/topopt) (MIT, early version) calculates from supports and loads where a part needs material, and returns an STL. It is a **separate program**: this skill only prepares its input with `export_topopt` and checks its result. `lighten --style skeleton` only looks similar; it knows nothing about loads.

## When it is worth it

- The part carries a real, known load, and weight, stiffness or plastic matters.
- It has room around it: the more space the shape may use, the better the result.
- Not for everyday holders, thin plates, snap hooks, TPU, or parts whose loads nobody can name. Try a rib or a triangle first and compare the grams with `3dps verify`; optimized shapes often need supports and take longer to print.

## Installation: ask first

Tell the user before installing: about 500 MB on disk, Apple silicon Macs or Linux x86_64 only, Python 3.13, 16 GB of memory recommended, and minutes to an hour of computing. Keep it in its own environment, never in the shared one:

```bash
git clone --depth 1 https://github.com/chartergroup/topopt <folder>/topopt
uv venv --python 3.13 <folder>/topopt-venv
uv pip install --python <folder>/topopt-venv/bin/python <folder>/topopt
```

Its optional extras have other licences: `verify` brings GPL packages and `pardiso` proprietary Intel ones. Mention that before adding them. Without `pardiso` it is slower on Linux.

## Prepare the problem

Agree on these with the user and show them as a draft, with the forces as marks: where it is held, where the load acts, in which directions, and what must stay free. Wrong loads give a shape that is strong in the wrong place.

```python
from threedps.helpers import *
from threedps.topopt import export_topopt, weight_n

print(export_topopt(
    HERE / "3dps-output" / "topopt",
    box(60, 30, 60),                                      # all the space the part may use
    fixed={"wall_plate": box(4, 30, 60)},                 # stays, does not move
    loads={"seat": at(box(12, 30, 4), 48, 0, 56)},        # stays, carries the load
    keep_out={"screw_hole_top": screw, "screw_hole_low": screw2},   # with room for the screwdriver
    cases={"hang": {"seat": weight_n(2)},                 # 2 kg, three times over
           "bump": {"seat": [0, 20, 0]}},                 # newtons, sideways
    material="petg", fraction=0.3,
))
```

- Model it **as it is used**, Z up, so that weights pull down.
- Always add a second case from the side. A part that is optimized for one direction only breaks when it is bumped.
- Fix every entry in `warnings`; thin plates need smaller voxels. `fraction` is the share of the space that may be filled.

## Run and judge

Run the commands it prints, one after the other: `check` (time and memory; tell the user), `render` (look at the regions and the arrows of the forces), then `run` in the background. Afterwards:

1. Read its output for `load path` and `verdict`. A load that is not joined to a support means too little material.
2. Turn `final.stl` into its print position with `3dps mesh transform`. The layers should run along the main load.
3. Run `3dps verify` with the user's brief, like for any other part. Overhangs are normal here. Ask about supports, or split the part.
4. Compare grams, time and supports with the simple design, and recommend the simple one when the gain is small.
5. Show the result and get an approval, because the shape is new.

**What it does not prove**: it calculates with solid, even plastic. Layers are weaker across Z, infill is not solid, and plastic creeps. Print loaded areas with more walls, do a load test with about three times the real weight, and never call it certified. All safety gates stay as they are.
