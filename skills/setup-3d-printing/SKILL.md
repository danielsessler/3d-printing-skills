---
name: setup-3d-printing
description: Set up or repair a local 3D-printing workshop for agents — create the shared Python environment, detect installed slicers (Bambu Studio, OrcaSlicer, PrusaSlicer) and real printer/material presets, and write user-level config. Use before make-stl or verify-print, or when no slicer/printer profile is configured yet.
license: MIT
---

# Setup 3D printing

One-time (and repair) setup for this machine. Everything is **detected locally and stored in user-level config** — the skills never hardcode a printer, slicer, or material. The shared command is `3dps` inside the shared venv (default `~/.local/share/3d-printing-skills/venv`, overridable with `THREEDPS_VENV`, `THREEDPS_CONFIG_DIR`, `THREEDPS_DATA_DIR`).

## Workflow

### 1. Bootstrap the shared environment

Run the bundled stdlib-only script with any Python 3:

```bash
python3 <this-skill-dir>/scripts/setup.py
```

It will:
1. Find `uv`; if missing, it **asks before** running `brew install uv` (or prints alternatives). With `--yes` it runs the shown command after you have the user's confirmation. Do not pass `--yes` silently — there is a system-level install involved, and `--yes` approves the commands printed by that run (install `uv`, and separately OrcaSlicer if `--install-orcaslicer` was requested). For separate consent, run bootstrap first without `--install-orcaslicer`, then the slicer offer later.
2. Create the shared venv with Python 3.12 and install the bundled `3dps` package (`printlint` is pinned to git tag v0.7.0; the other dependencies use bounded version ranges, not exact pins).
3. Run `3dps doctor`: `ok` means the static engine is usable (venv + deps + printlint); `sliced_ready` additionally requires an installed slicer and saved workshop config. A missing slicer does **not** make the engine unusable — static verification still works.

To approve the shown system-level installs after the user agrees, re-run with `--yes`:

```bash
python3 <this-skill-dir>/scripts/setup.py --yes
```

**Slicer installation policy**
- Use a slicer that is already installed (Bambu Studio, OrcaSlicer, PrusaSlicer). **Never install another slicer while any usable one exists.** Installing `uv` (needed for the Python environment) is a separate step from consenting to install a slicer.
- If **no** slicer is installed and the user has no preference, prefer **OrcaSlicer**. Only then offer, after a separate explicit confirmation:
  ```bash
  python3 <this-skill-dir>/scripts/setup.py --install-orcaslicer
  ```
  which asks before running `brew install --cask orcaslicer`. Never install silently; other OSes: print the official install step for the user. If slicer detection itself fails, the script does not assume "no slicer" and does not offer an install.

Check environment any time:

```bash
<venv>/bin/3dps doctor --require 0.8.0
```

### 2. Detect what is installed

```bash
<venv>/bin/3dps setup detect --json
```

This reports installed slicers (including Linux AppImage/Flatpak installs), their executable/launch paths, versions, preset profile roots, `configured_slicer`, `detected_preference` and `backend_selection`. Never assume a printer from the repo — only from this detection + the user's answers. If the configured backend differs from the detected preference (for example config still pins PrusaSlicer after OrcaSlicer was installed), the output says so; reconfigure with `--backend orcaslicer` or `--backend auto` (or pass `--slicer` for a one-off verify).

### 3. Configure printer & presets (ask the user)

Ask the user (at most 3 questions at a time; propose detected defaults):
1. **Which printer / nozzle** will be used? List candidates from the installed slicer:
   ```bash
   <venv>/bin/3dps setup presets --backend <bambu-studio|orcaslicer|prusaslicer> --kind machine --match "<text>"
   ```
2. **Which material** is loaded first (PLA, PETG, ABS, ASA, TPU, PA, PC)?
3. Anything already calibrated (clearance, max overhang, flow multiplier)? If unknown, leave uncalibrated — verify-print will recommend a test coupon.

Then write the config:

```bash
<venv>/bin/3dps setup configure \
  --backend <backend> \
  --printer "<printer model>" \
  --nozzle 0.4 --layer-height 0.2 --material pla \
  [--bed-type "<build plate name in the slicer>"]
```

Optional explicit overrides if auto-selection is wrong: `--machine-preset`, `--process-preset`, `--filament-preset`. The command:
- resolves real profile files (including `inherits`/`include` chains) from the slicer's preset tree, keeping vendor variants separate,
- **validates** the machine/process/filament triple (printer model match, nozzle, `compatible_printers`, filament `filament_type` — e.g. support materials are rejected); an unknown printer or incompatible preset is an error, never silently substituted,
- derives bed size from the machine preset,
- sets the build-plate type for Bambu Studio/OrcaSlicer (**ask which plate the user prints on** and pass it as `--bed-type`; without an answer it falls back to `Textured PEI Plate`, because some plates are refused for PETG, ABS or ASA),
- maps compatible filament presets for every supported material (canonical names; aliases like `nylon` accepted),
- saves to `~/.config/3d-printing-skills/config.json`.

**Show the selected presets, derived bed size, bed type and printer name to the user and ask them to confirm** before relying on them. `--printer` or `--machine-preset` is required the first time: the tool never guesses a printer. If the user does not know the model, help them find it, or stay with static checks. Changing only the layer height at verify time picks the nearest profile and overrides layer height; an unavailable nozzle size is an error.

**PrusaSlicer note**: v1 needs explicit absolute, existing `.ini` paths via `--machine-preset`, `--process-preset`, `--filament-preset`; check with `3dps setup presets --backend prusaslicer`. The filament preset must match the brief material. Bambu Studio and OrcaSlicer auto-resolve JSON presets.

### 4. Ask how improvements should be applied

Always ask this, even when no slicer is installed: *"When a check finds something to improve, should I ask you which changes to make, or apply safe fixes automatically?"*

- **ask** (recommended): the user picks from a list with expected savings.
- **auto**: the agent applies safe geometry fixes itself and reports what it changed. It still asks about supports, material, fits, budgets, fewer walls, removing features, hollowing, splitting a part, and reorienting loaded parts.

```bash
<venv>/bin/3dps setup preferences --improvements <ask|auto>
```

Never choose for the user. Until they answer, `ask` applies. Re-run the command to change it.

Also ask *"Does your printer have an enclosure?"* It decides whether large ABS, ASA or nylon parts and any PC part get a warping warning:

```bash
<venv>/bin/3dps setup preferences --enclosure <yes|no>
```

The answer is cleared when a different printer is configured.

### 5. Optional calibration

Recommend printing a coupon once for a new printer/material, and say what it is for: a small test print that shows which gap fits well on this printer. Trying the loose peg is enough, no calipers needed.

```bash
<venv>/bin/3dps coupon   # writes ./3dps-output/coupon.stl (git-ignored)
# after printing, try the loose peg in each socket; record the clearance of the one that fits:
<venv>/bin/3dps calibrate record --material petg --clearance-kind snug --clearance-mm 0.15
<venv>/bin/3dps calibrate show
```

Calibration values in user config override built-in heuristics in `verify-print`. Notes:
- `clearance_mm`, `max_overhang_deg` and `flow_multiplier` affect checks/slicing (flow is applied to the filament flow ratio when slicing).
- `shrinkage_pct` is recorded for reference only; it is not auto-applied to geometry.
- Values are stored per material and nozzle (`petg@0.4`), defaulting to the workshop material and nozzle, so calibrate each filament separately. Older shared values still apply, except to a material other than the one they were tagged with.
- Calibration values are range-validated (finite; clearance ≥ 0 mm; overhang in (0, 90]; flow > 0; shrinkage 0–100%) and require at least one value; garbage is rejected.

**Print log**: `3dps log add` records how prints turned out, and later checks learn from it: gaps that fitted, problems and their fixes. It is one local file, `prints.json` in the data folder. Tell the user that it exists; `3dps log show` prints it and `3dps log remove <number>` deletes an entry. A value from `calibrate record` goes before the log.

User config values (nozzle, layer height, bed, default material, price per gram) apply to brief fields that are not explicitly set.

## Rules

- **Ask before any system-level install**: `uv` via Homebrew and any slicer are separate consents. Never run `sudo`.
- **No hardcoded hardware** in skills, briefs, or repo defaults. User config is per machine and local.
- **Local only**: scripts and slicing run locally; nothing is uploaded or sent to a printer.
- If the configured slicer disappears or config is missing, `verify-print` still works in static mode; re-run this setup to restore `READY (sliced)` capability.
- After updating the skills, re-run `scripts/setup.py` so the installed `3dps` engine matches them.
- If `doctor` reports missing dependencies, re-run `scripts/setup.py` to repair the shared venv.

See `references/config-and-profiles.md` and `references/slicers.md` for file locations, config schema and slicer details.
