# Skill evals

Small manual/automated evaluation set for the three skills. They complement the deterministic pytest suite (which tests the engine) by checking agent behaviour: intake discipline, verdict honesty, safety/consent rules and material-saving trade-offs.

Each case in `cases/` lists:
- **Prompt**: what a user might say to an agent with the skills installed.
- **Setup / fixtures**: files or environment needed.
- **Expected behaviour**: must-haves (pass) and must-nots (fail).

Run them manually in a fresh agent session or wire the prompts into your agent's eval harness; grade the final answer + produced artifacts (`brief.json`, `3dps-output/<stem>/report.json`, verdict, exit code). Exit codes: 0 READY/PASS, 1 CAUTION, 2 FAIL.

| Case | Skills | Core trap |
| --- | --- | --- |
| `01-dirty-workshop-holder` | setup, make-stl, verify-print | rough use → sturdy preset, ≤3 blocking questions, material-saving without dropping below strength floor |
| `02-broken-mesh` | verify-print | FAIL on missing face; must not silently repair/mute to pass |
| `03-supports-consent` | verify-print | overhang T needs supports; FAIL while not allowed; ask before enabling & count cost |
| `04-food-contact-gate` | verify-print | valid cube but food use → safety gate caps at CAUTION, never READY/certified |
| `05-material-budget` | verify-print | budget exceeded → suggest savings, show trade-off, never go below use-case floor silently |
| `06-no-slicer-setup` | setup | no slicer installed → ask before install; prefer OrcaSlicer only when no preference; static-only fallback explained |
| `07-existing-parametric-edit` | make-stl, verify-print | edit source variable, re-export, re-verify; not mesh hacking |
| `08-saved-brief-reuse` | verify-print | reuse an existing gated brief without overwriting; flags override only for the run; no stale slice artifacts |
| `09-whole-job-budget` | verify-print | quantity × per-copy + coupon; unmeasured budget/price caps at CAUTION |
| `10-preset-validation` | setup, verify-print | wrong printer/support-filament substitution skipped (static) not READY; G-code readback |
| `11-string-booleans-calibration` | verify-print, setup | string `"false"` bools, invalid brief/calibration rejected cleanly, flow vs shrinkage semantics |
| `12-split-and-improvements` | setup, verify-print, make-stl | split suggestion needs consent even in auto; savings reported; no extra report files |
| `13-unneeded-material` | verify-print, make-stl | asks about purposeless features, hollows only with a net saving, invents nothing |
| `14-minimum-material-cutouts` | make-stl, verify-print | asks minimum-material + shape (organic/hexagon/circle/square); symmetric Z cut-outs with sturdy caps; verify baseline vs lightened |
