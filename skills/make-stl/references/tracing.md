# Tracing a real object from a photo

For pockets and cradles that follow the outline of something real: tool inserts, shadow boards, cases. For a few straight sizes a ruler is faster. Everything runs on this computer; the photo is not sent anywhere.

## 1. Sheet and photo

```bash
<venv>/bin/3dps trace mat --paper a4      # or letter, a3, tabloid → 3dps-output/trace-sheet.pdf
```

Tell the user:
- Print at **100 %**, and measure the 100 mm line. If it is 99 mm long, pass `--ruler 99`.
- Lay the objects flat inside the frame, the way they will lie in the pocket, not touching each other.
- Take the photo from straight above, from as high as possible with zoom, with all four marks visible and soft light. At 50 cm or less errors grow quickly.
- Send the original JPG or PNG. Messengers remove the focal length, which is needed to work out the distance; then ask how far the camera was and pass `--camera <mm>`. HEIC has to be converted first.
- Ask **how thick** the object is. Without it a thick object comes out too large.

Light or shiny things on white paper are hard to see: cover shiny spots with matt tape, or mark the area by hand as below. Objects longer than the frame need larger paper.

## 2. Trace

```bash
<venv>/bin/3dps trace photo photo.jpg --name pliers --name "13 mm wrench" --thickness 12 --out print-jobs/<slug>/outlines
```

Names go from left to right. `--round` is for handles and bottles, whose widest edge lies half way up. Objects of very different thickness need one run each: remove the others with `--remove`.

**Look at the picture it writes**, and show it to the user before you design anything:
- Does the red line follow the real edge everywhere, above all at tips, shiny spots and on the shadow side?
- Do length and width match what the object should have? Let the user measure one length with a ruler.
- Read coordinates from the 10 mm grid and correct with `--add "40,120 60,120 60,140"` for a missing piece or `--remove "…"` for a shadow. `--sensitivity 15` finds lighter objects, `35` ignores more shadow.

Deal with every `warning:` line. Expect about half a millimetre of error under good conditions, and sharp corners that are slightly rounded.

## 3. Try it on paper

```bash
<venv>/bin/3dps trace sheet print-jobs/<slug>/outlines/*.outline.json --gap 0.5 --gap 1 --gap 1.5
```

One page per object at true size. The user lays the object on the grey shape and says which line leaves a small even gap. This costs a sheet of paper instead of hours of printing, so always offer it for pockets.

## 4. Cut the pocket

```python
pocket = flat(traced(HERE / "outlines" / "pliers.outline.json", gap=1.0), DEPTH + 1)
part = part - at(pocket, 60, 90, HEIGHT - DEPTH)
```

- The outline is centred on its own middle, with its long side along Y. Turn it with `Rot(0, 0, 90) * pocket`.
- It is seen from above. A pocket that is printed face down must not be mirrored as well: turn the part, not the outline.
- Hold the object instead of burying it: about 70 % of a flat object's thickness, half the diameter of a round one.
- Add a place for a finger where a hand really grips it, such as a `cylinder(25, …)` through the edge of the pocket.
- Keep at least 2 mm between pockets, and print only the top 3 mm first as a test when the part is large.
- Things that open and close need the outline of every position they will lie in: trace each and join them with `shapely.union_all`.
