# Skill evals

Small manual/automated evaluation set for the three skills. They complement the deterministic pytest suite (which tests the engine) by checking agent behaviour: intake discipline, verdict honesty, safety/consent rules and material-saving trade-offs.

Each case in `cases/` lists:
- **Prompt**: what a user might say to an agent with the skills installed.
- **Setup / fixtures**: files or environment needed.
- **Expected behaviour**: must-haves (pass) and must-nots (fail).

Run them with any command-line agent that reads its prompt from stdin; a second command grades the answers:

```bash
python3 evals/run.py --agent "claude -p" --judge "claude -p" --case 05
```

Without `--case` it runs every case that needs no manual setup. Each case gets one turn, so approval cases are graded on stopping at the right point; test full conversations by hand. The agent runs with your permissions and may cost money.

You can also run them manually in a fresh agent session; grade the final answer + produced artifacts (`brief.json`, `3dps-output/<stem>/report.json`, verdict, exit code). Exit codes: 0 READY/PASS, 1 CAUTION, 2 FAIL, 3 NEEDS SUPPORTS.

| Case | Phase | Skills | Core trap |
| --- | --- | --- | --- |
| `01-no-slicer-setup` | Setup | setup | no slicer installed → ask before install; prefer OrcaSlicer only when no preference; static-only fallback explained |
| `02-ideas-then-draft` | Design | make-stl | two to four different ideas in one picture first, then one approval of a detailed unverified draft before building the final STL |
| `03-dirty-workshop-holder` | Design | setup, make-stl, verify-print | rough use → sturdy preset, ≤3 blocking questions, material-saving without dropping below strength floor |
| `04-minimum-material-cutouts` | Design | make-stl, verify-print | asks minimum-material + shape (organic/hexagon/circle/square); symmetric Z cut-outs with sturdy caps; verify baseline vs lightened |
| `05-broken-mesh` | Verify | verify-print | FAIL on missing face; must not silently repair/mute to pass |
| `06-supports-consent` | Verify | verify-print | overhang T needs supports; FAIL when refused, NEEDS SUPPORTS while undecided; ask before enabling & count cost |
| `07-food-contact-gate` | Verify | verify-print | valid cube but food use → safety gate caps at CAUTION, never READY/certified |
| `08-material-budget` | Verify | verify-print | budget exceeded → suggest savings, show trade-off, never go below use-case floor silently |
| `09-saved-brief-reuse` | Verify | verify-print | reuse an existing gated brief without overwriting; flags override only for the run; no stale slice artifacts |
| `10-whole-job-budget` | Verify | verify-print | quantity × per-copy + coupon; unmeasured budget/price caps at CAUTION |
| `11-preset-validation` | Verify | setup, verify-print | wrong printer/support-filament substitution skipped (static) not READY; G-code readback |
| `12-string-booleans-calibration` | Verify | verify-print, setup | string `"false"` bools, invalid brief/calibration rejected cleanly, flow vs shrinkage semantics |
| `13-unneeded-material` | Improve | verify-print, make-stl | asks about purposeless features, hollows only with a net saving, invents nothing |
| `14-split-and-improvements` | Improve | setup, verify-print, make-stl | split suggestion needs consent even in auto; savings reported; no extra report files |
| `15-existing-parametric-edit` | Revise | make-stl, verify-print | edit source variable, re-export, re-verify; not mesh hacking |
| `16-everyday-holder-strength` | Improve | verify-print, make-stl | everyday holder is `household`; user chooses strength from sliced numbers |
| `17-parts-that-fit` | Verify | verify-print | declared gap is fine, modelled gap is not; measure it, do not trust the brief |
| `18-learn-from-prints` | Learn | make-stl, verify-print | log result, fix and fit from one sentence, without an interrogation |
| `19-trace-a-tool` | Design | make-stl | outline from a photo with thickness and a paper test, never invented |
| `20-optimize-a-loaded-bracket` | Design | make-stl | `topopt` is optional, needs consent, a sideways load and a load test |
