# Slicer backends (headless, local)

One adapter interface covers multiple slicers. Slicing is always local and never sends anything to a printer.

## Supported backends

| Backend | CLI | Preset format | v1 status |
| --- | --- | --- | --- |
| `bambu-studio` | `/Applications/BambuStudio.app/Contents/MacOS/BambuStudio`, `bambu-studio`, `BambuStudio` | JSON | Full: detected, presets resolved, sliced, results parsed |
| `orcaslicer` | `OrcaSlicer.app`, `orca-slicer` | JSON (same CLI family) | Full adapter using same JSON path; detection + presets generic |
| `prusaslicer` | `PrusaSlicer.app`, `prusa-slicer` | INI | Best-effort: needs explicit `.ini` preset paths; G-code header parsing |

**Install policy**: use whatever is already installed. Ask the user before installing anything. Only if **no** slicer exists and the user has no preference, suggest/install **OrcaSlicer** (`setup.py --install-orcaslicer`, after confirmation).

## How slicing runs (Bambu Studio / OrcaSlicer family)

For a verify run the engine writes a temporary work dir containing fully resolved `machine.json`, `process.json`, `filament.json` and invokes:

```bash
<binary> \
  --load-settings "<machine.json>;<process.json>" \
  --load-filaments "<filament.json>" \
  --slice 0 \
  --export-3mf ready.3mf \
  --outputdir "<job-out-dir>" \
  --datadir "<temp-datadir>" \
  "<model.stl>"
```

Process overrides applied to `process.json` before slicing, from the use-case preset:
- `wall_loops` (perimeters; use-case recommended, or minimum when `efficiency_priority == "material"`)
- `sparse_infill_density` (e.g. `25%`)
- `sparse_infill_pattern` (e.g. `gyroid`)
- `enable_support` = `1` only when brief allows supports **and** overhang area > 1 mm²; otherwise `0`.

No GUI, no network, no printer connection. A fresh `--datadir` keeps the user's slicer state untouched.

## Outputs parsed

| File | Used for |
| --- | --- |
| `result.json` | `return_code`, `error_string`, per-plate `warning_message`, layer/settings metadata |
| `plate_1.gcode` (or `ready.gcode`) | header comments: `total filament length [mm]`, `total filament weight [g]`, `model printing time`, `total layer number`; if filament density was missing the engine computes grams from length × π(1.75/2)² × density/1000 |
| `ready.3mf` | slicer-ready project artifact |

`READY (sliced)` requires: slicer exit success + G-code produced + no warnings from the report/our rules + no safety gate + within budget.

## PrusaSlicer

`verify` calls `prusa-slicer --export-gcode --output ready.gcode --load <machine.ini> --load <process.ini> --load <filament.ini> [--support-material] [--perimeters N] [--fill-density X] model.stl` and parses the G-code header (`; filament used [g] = ...`, `; estimated printing time (normal mode) = ...`).

v1 requires absolute `.ini` paths because PrusaSlicer's preset storage differs from the JSON bundles:

```bash
3dps setup configure --backend prusaslicer \
  --machine-preset /path/to/machine.ini \
  --process-preset /path/to/process.ini \
  --filament-preset /path/to/filament.ini
```

## Troubleshooting

- **"No supported slicer found"** → install one with user confirmation, or run static-only (`--no-slice`).
- **"Preset ... inherits ..., which was not found"** → the profile roots index is incomplete (custom install path). Pin preset names or pass a complete profile; or run `3dps setup presets` to inspect.
- **Slice failed with "Invalid option"** → profile keys vary by slicer version; inspect `slice.error` in the JSON report and the profile version in `config.json`.
- **No filament weight (`0.00 g`)** → density comes from resolved filament profile; the engine falls back to length/density. Check `slice.settings.filament_density` in the report.
- **Warnings in `result.json`** → surfaced as `SLICE-002` finding and keep the verdict at `CAUTION`.
