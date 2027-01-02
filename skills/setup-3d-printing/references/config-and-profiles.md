# Config, paths and profiles

All state is user-level so the skills work from any project directory. Nothing in the repo assumes a specific printer or slicer.

## Paths

| Purpose | Default | Override env var |
| --- | --- | --- |
| Config dir | `~/.config/3d-printing-skills/` | `THREEDPS_CONFIG_DIR` |
| Data dir | `~/.local/share/3d-printing-skills/` | `THREEDPS_DATA_DIR` |
| Shared venv | `<data dir>/venv` | `THREEDPS_VENV` |
| Config file | `<config dir>/config.json` | — |
| Print log | `<data dir>/prints.json` | — |

Environment variable names must start with a letter (shell limitation), hence `THREEDPS_*`.

## `config.json` schema (v1)

```json
{
  "schema_version": 1,
  "printer": {
    "name": "<printer model>",
    "bed_mm": [220.0, 220.0, 250.0],
    "nozzle_mm": 0.4,
    "enclosed": null,
    "calibrated": false
  },
  "slicer": {
    "backend": "<bambu-studio | orcaslicer | prusaslicer>",
    "path": "<path to the slicer program>",
    "version": "<slicer version>",
    "profile_roots": ["<slicer profile folder>", "..."],
    "presets": {
      "machine": "<machine preset name>",
      "process": "<process preset name>",
      "filament": "<filament preset name>"
    },
    "filaments": {
      "pla": "<pla preset name>",
      "petg": "<petg preset name>"
    },
    "bed_type": "<build plate name in the slicer>",
    "command_prefix": []
  },
  "materials_available": ["abs", "asa", "pa", "pc", "petg", "pla", "tpu"],
  "calibration": {
    "clearance_mm": {},
    "shrinkage_pct": 0.0,
    "max_overhang_deg": null,
    "flow_multiplier": 1.0,
    "profiles": {
      "petg@0.4": {"clearance_mm": {"snug": 0.15}, "max_overhang_deg": 50}
    },
    "measurements": []
  },
  "defaults": {
    "layer_height_mm": 0.2,
    "supports_allowed": false,
    "efficiency_priority": "balanced",
    "material": "pla",
    "price_per_g": null,
    "improvement_mode": "ask"
  }
}
```

Notes:
- `printer.bed_mm` is derived from the selected machine preset's `printable_area` and `printable_height` (fallback `[220, 220, 250]`).
- `printer.enclosed` is `true`, `false` or `null` (not known); set it with `3dps setup preferences --enclosure yes|no`.
- Areas the printer keeps clear are read from the machine preset (`bed_exclude_area`) when needed, not stored here.
- `slicer.presets` are real preset names from the installed slicer. `slicer.filaments` maps each supported material to a compatible filament preset; `verify` uses it when the brief material changes, or auto-selects another compatible one.
- `defaults.improvement_mode` is `ask`, `auto`, or `null` (not chosen yet, treated as `ask`). Set it with `3dps setup preferences --improvements ask|auto`.
- `calibration.profiles` holds values per material and nozzle and overrides engine defaults. The values directly under `calibration` are shared by all materials; they are used when no material was known, and in files from older versions.
- `defaults.material` is used for briefs without a material only when it suits the use case and environment.
- Running `setup configure` again keeps `slicer.bed_type` unless `--bed-type` is given.
- Values of the wrong type are ignored. If the file cannot be read, commands warn and use defaults, `doctor` reports `config_readable`, and the next save keeps a backup.
- No config file yet? `verify` and `make-stl` still work with generic defaults (`[220,220,250]` bed, no slice → max `PASS (static)`).

## How setup finds things (generic, no hardcoded hardware)

Detection checks standard application paths and `PATH` per backend, then collects preset roots:

- **Bambu Studio** (macOS app `/Applications/BambuStudio.app`):
  - app profiles: `Contents/Resources/profiles` (vendor bundles, base/template profiles)
  - user system cache: `~/Library/Application Support/BambuStudio/system`
  - user presets: `~/Library/Application Support/BambuStudio/user/*/`
  - Linux equivalents under `~/.config/BambuStudio`; binary names `bambu-studio`/`BambuStudio`.
- **OrcaSlicer**: `/Applications/OrcaSlicer.app`, `~/Library/Application Support/OrcaSlicer` (or `~/.config/OrcaSlicer`), binary `orca-slicer`/`OrcaSlicer`.
- **PrusaSlicer**: `/Applications/PrusaSlicer.app` or `prusa-slicer`; v1 expects explicit `.ini` preset paths in `setup configure`.
- **Linux extras**: AppImages in `~/Applications`, `~/bin`, `~/.local/bin`, `/opt`, `/usr/local/bin`; Flatpak apps via `flatpak list --app` (run with `flatpak run <app-id>`, stored in `slicer.command_prefix`); profile roots also include `~/.var/app/<id>/config/<Slicer>`. `slicer.command_prefix` is `[]` for normal binaries.

## Preset resolution (Bambu Studio / OrcaSlicer)

Profile JSON files use `inherits` and `include` chains (e.g. a filament inherits `Bambu PLA Basic @base`, which inherits `fdm_filament_pla`, and includes a template). The engine indexes all JSON presets from the roots (later roots override earlier same-name entries) and flattens each profile recursively before handing it to the slicer CLI, so density, temperatures, machine geometry and process settings are fully resolved.

Selection:
- **machine**: matched to `--printer` tokens + nozzle (e.g. `<printer model>` + 0.4 → its 0.4-nozzle machine preset).
- **process**: layer height + nozzle + **`compatible_printers` contains the chosen machine preset** (so a printer picks the process profile explicitly compatible with its machine preset). Prefers "Standard".
- **filament**: material name + `compatible_printers` contains machine; prefers Basic/Generic presets, avoids Matte/Silk/CF/support unless explicitly chosen.

You can always pin explicit names or paths via `3dps setup configure --machine-preset ... --process-preset ... --filament-preset ...`.

## Listing presets

```bash
3dps setup presets --backend <backend> --kind machine --match "<printer>"
3dps setup presets --backend orcaslicer --kind filament --match "PETG"
3dps setup presets --backend prusaslicer
```
