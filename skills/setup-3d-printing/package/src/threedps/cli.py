"""Command-line interface for the shared 3dps engine."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from . import __version__, outcomes
from .data import STRENGTHS
from .draft import FRONTS, VIEWS
from .paths import IMPROVEMENT_MODES


def _positive_int_arg(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"must be a positive integer, got {value!r}") from exc
    if number < 1:
        raise argparse.ArgumentTypeError(f"must be a positive integer, got {value!r}")
    return number


def _cutout_shape_arg(value: str) -> str:
    from .data import normalize_cutout_shape

    try:
        return normalize_cutout_shape(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _print_json(data: Any) -> None:
    print(json.dumps(data, indent=2))


def _cmd_presets(args: argparse.Namespace) -> int:
    from .data import list_presets

    data = list_presets()
    if args.json:
        _print_json(data)
    else:
        print("Use-case presets:")
        for name, preset in data["use_cases"].items():
            print(
                f"  {name:16s} walls>={preset['min_wall_mm']}mm perims={preset['min_perimeters']} "
                f"infill={preset['infill_pct']}% material={preset['material_preferences']} "
                f"supports={preset['supports_policy']} safety_gate={preset['safety_gate']}"
            )
        print("\nMaterials:")
        for key, mat in data["materials"].items():
            print(
                f"  {key:6s} {mat['name']:16s} heat~{mat['heat_deflection_c']}°C uv={mat['uv_resistance']} "
                f"impact={mat['impact']} density={mat['density_g_cm3']}"
            )
        print(f"\n{data['materials_disclaimer']}")
    return 0


def _cmd_setup(args: argparse.Namespace) -> int:
    from . import setup_logic
    from .slicers import SlicerError

    try:
        if args.setup_action == "detect":
            data = setup_logic.detect_environment()
            if args.json:
                _print_json(data)
            else:
                print(f"Config: {data['config_path']} (exists={data['config_exists']})")
                print(f"Venv:   {data['venv']}")
                if data["slicers"]:
                    print("Detected slicers:")
                    for s in data["slicers"]:
                        print(f"  - {s['backend']}: {s['path']} (version {s.get('version') or 'unknown'})")
                        print(f"    profile roots: {len(s.get('profile_roots', []))} found")
                else:
                    print("No supported slicer installed. Suggested if the user has no preference: orcaslicer.")
                print(f"Configured: {data['configured_slicer'] or 'not yet'} (selection: {data.get('backend_selection')})")
                if (
                    data.get("configured_slicer")
                    and data.get("detected_preference")
                    and data["configured_slicer"] != data["detected_preference"]
                ):
                    print(
                        f"Note: configured backend {data['configured_slicer']!r} differs from preferred detected "
                        f"{data['detected_preference']!r}. Use `3dps setup configure --backend "
                        f"{data['detected_preference']}` (or --backend auto) to switch."
                    )
                print(f"Printer: {data['configured_printer']}")
            return 0
        if args.setup_action == "configure":
            data = setup_logic.configure(
                backend=args.backend,
                printer_name=args.printer,
                nozzle_mm=args.nozzle,
                layer_height_mm=args.layer_height,
                material=args.material,
                machine_preset=args.machine_preset,
                process_preset=args.process_preset,
                filament_preset=args.filament_preset,
                bed_type=args.bed_type,
            )
            if args.json:
                _print_json(data)
            else:
                print(f"Saved config: {data['config_path']}")
                print(f"Slicer: {data['backend']} ({data['path']})")
                print(f"Presets: {data['presets']}")
                if data.get("bed_type"):
                    print(f"Bed type: {data['bed_type']}")
                print(f"Printer: {data['printer']}")
                print(f"Filaments mapped: {sorted(data['filaments'].keys())}")
                if data.get("note"):
                    print(f"Note: {data['note']}")
            return 0
        if args.setup_action == "preferences":
            data = setup_logic.preferences(
                improvements=args.improvements,
                enclosed=None if args.enclosure is None else args.enclosure == "yes",
            )
            if args.json:
                _print_json(data)
            else:
                print(f"Improvements: {data['improvement_mode'] or 'not chosen yet (treated as ask)'}")
                print(f"Printer enclosure: {({True: 'yes', False: 'no'}).get(data['enclosed'], 'not known')}")
            return 0
        if args.setup_action == "presets":
            data = setup_logic.preset_listing(args.backend, kind=args.kind, match=args.match)
            if args.json:
                _print_json(data)
            else:
                for k, v in data.items():
                    if isinstance(v, list):
                        print(f"{k} ({len(v)}):")
                        for name in v[: args.limit]:
                            print(f"  {name}")
                        if len(v) > args.limit:
                            print(f"  ... {len(v) - args.limit} more (use --match or --limit)")
                    else:
                        print(f"{k}: {v}")
            return 0
    except SlicerError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 2


def _cmd_doctor(args: argparse.Namespace) -> int:
    from .paths import load_config
    from .setup_logic import doctor

    data = doctor(require=args.require)
    if args.json:
        _print_json(data)
    else:
        print(
            f"Engine: {'OK' if data['ok'] else 'INCOMPLETE'} · "
            f"sliced-ready: {data.get('sliced_ready', data['fully_configured'])} · "
            f"fully configured: {data['fully_configured']}"
        )
        printer = load_config()["printer"]
        bed = " × ".join(f"{v:g}" for v in printer["bed_mm"])
        print(f"Printer: {printer['name'] or 'not set, assuming'} · bed {bed} mm · nozzle {printer['nozzle_mm']:g} mm")
        for c in data["checks"]:
            status = "OK  " if c["ok"] else "NEED"
            print(f"[{status}] {c['name']}: {c['detail']}")
            if not c["ok"] and c.get("fix"):
                print(f"       fix: {c['fix']}")
    return 0 if data["ok"] else 1


def _cmd_init_job(args: argparse.Namespace) -> int:
    from .brief import normalize_brief, save_brief

    slug = args.slug
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", slug):
        print(
            "error: slug must start with a letter/digit and contain only letters, digits, '.', '_' or '-' (no path separators)",
            file=sys.stderr,
        )
        return 2
    out_dir = Path(args.out) if args.out else Path.cwd() / "print-jobs" / slug
    if out_dir.exists() and not out_dir.is_dir():
        print(f"error: job output path is not a directory: {out_dir}", file=sys.stderr)
        return 2
    brief_path = out_dir / "brief.json"
    part_path = out_dir / "part.py"
    if not args.force and (brief_path.exists() or part_path.exists()):
        print(
            f"error: job already exists at {out_dir} (brief.json or part.py present). "
            "Use --force to rewrite brief.json (existing part.py is preserved).",
            file=sys.stderr,
        )
        return 2
    raw: dict[str, Any] = {
        "name": slug,
        "use_case": args.use_case,
        "environment": args.environment,
    }
    if args.material is not None:
        raw["material"] = args.material
    if args.description:
        raw["description"] = args.description
    if args.strength:
        raw["strength"] = args.strength
    if getattr(args, "minimize_material", False):
        raw["minimize_material"] = True
    if getattr(args, "cutout_shape", None):
        raw["cutout_shape"] = args.cutout_shape
    try:
        normalized = normalize_brief(raw)
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    normalized["assumptions"] = [
        "Defaults filled automatically for this use case; edit before printing if any assumption is wrong."
    ]
    out_dir.mkdir(parents=True, exist_ok=True)
    brief_path = save_brief(normalized, brief_path)
    if not part_path.exists():
        part_path.write_text(_PART_TEMPLATE.replace("__SLUG__", slug))
    result = {"job_dir": str(out_dir.resolve()), "brief": str(brief_path.resolve()), "part_script": str(part_path.resolve())}
    if args.json:
        _print_json(result)
    else:
        print(f"Created job in {out_dir.resolve()}")
        print("  brief.json  (edit before printing; record assumptions)")
        print("  part.py     (edit parameters, then: <shared-venv>/bin/python part.py)")
        print(f"Verify exported STL with: 3dps verify {out_dir / 'part.stl'} --brief {brief_path}")
    return 0


_PART_TEMPLATE = '''"""Parametric part — __SLUG__

Edit the named dimensions at the top, then run this file with the shared env:
    <shared-venv>/bin/python part.py
It exports part.stl in print orientation (Z=0 seated) and prints a quick check.
"""

import json
from pathlib import Path
from threedps.helpers import *  # noqa: F401,F403 - box, cylinder, hole, tray, export_part ...

# --- Named dimensions (mm) ------------------------------------------------
LENGTH = 40.0
WIDTH = 25.0
HEIGHT = 12.0
WALL = 2.0
HOLE_D = 3.4          # M3 clearance hole
CLEARANCE = 0.2       # per-side clearance


def build():
    """Return the build123d solid. Keep sizes as expressions of the variables above."""
    body = box(LENGTH, WIDTH, HEIGHT)
    # Example features (replace with the real design):
    body = hole(body, HOLE_D, LENGTH / 2, WIDTH / 2)
    return body


def main() -> None:
    part = build()
    out = Path(__file__).with_name("part.stl")
    export_part(part, out)  # STL, seated on Z=0
    # Optional lightweighting when brief.minimize_material is true:
    #   from threedps.lightweight import lighten_stl
    #   base = Path(__file__).with_name("base.stl"); export_part(build(), base)
    #   lighten_stl(base, out, shape="organic", symmetry="auto")  # see `3dps lighten --help`
    # It keeps the solid part when cut-outs would not clearly save plastic. Verify both versions.
    info = check_export(out)
    print(json.dumps({
        "stl": str(out),
        "extents_mm": info["extents_mm"],
        "watertight": info["watertight"],
        "volume_mm3": info["volume_mm3"],
    }))


if __name__ == "__main__":
    main()
'''


def _report_is_for(report: Path, model: Path) -> bool:
    try:
        return json.loads(report.read_text(encoding="utf-8")).get("file") == str(model)
    except (OSError, ValueError, AttributeError):
        return False


def _load_verify_brief(args: argparse.Namespace, model: Path, out_dir: Path) -> tuple[dict[str, Any], bool]:
    """Brief for one model with command-line overrides, and whether it is new and should be saved."""
    from .brief import load_brief, normalize_brief

    is_new = False
    if args.brief:
        brief = load_brief(args.brief)
    else:
        candidates = [model.parent / "brief.json", out_dir / "brief.json"]
        if not args.out:
            # Briefs saved by versions that wrote <stem>.verify/ may hold a safety gate.
            candidates.append(model.parent / f"{model.stem}.verify" / "brief.json")
            # Before 0.4.0 part.step and part.stl shared one folder; its report tells whose brief it is.
            shared = out_dir.with_name(model.stem)
            if shared != out_dir and _report_is_for(shared / "report.json", model):
                candidates.append(shared / "brief.json")
        existing = next((c for c in candidates if c.is_file()), None)
        if existing is not None:
            brief = load_brief(existing)
        else:
            is_new = True
            raw: dict[str, Any] = {"name": model.stem}
            if args.use_case:
                raw["use_case"] = args.use_case
            if args.material:
                raw["material"] = args.material
            if args.printer:
                raw["printer"] = args.printer
            if args.strength:
                raw["strength"] = args.strength
            brief = normalize_brief(raw)
            brief["assumptions"] = [
                "No brief supplied: assumed household/indoor/no load/no material specified; pass --brief or edit brief.json for accurate use-case checks."
            ]
    old_use_case = brief.get("use_case")
    if args.use_case:
        brief["use_case"] = args.use_case
        if args.use_case != old_use_case:
            brief["efficiency_priority"] = None
    if args.material:
        brief["material"] = args.material
    if args.printer:
        brief["printer"] = args.printer
    if args.strength:
        brief["strength"] = args.strength
    if args.use_case or args.material or args.printer or args.strength:
        brief = normalize_brief(brief)
    return brief, is_new


def _cmd_verify(args: argparse.Namespace) -> int:
    from . import paths as pths
    from .brief import save_brief
    from .report import BUDGET_FIELDS, combine_pieces, render_combined, render_summary
    from .verify import slice_together, verify_model

    config = pths.load_config()
    # The same file given twice is a piece that is printed twice.
    copies = Counter(str(Path(name).resolve()) for name in args.file)
    several = len(args.file) > 1
    jobs: list[tuple[Path, Path, dict[str, Any], bool]] = []
    for name in dict.fromkeys(copies):
        file_path = Path(name)
        if not file_path.is_file():
            print(f"error: model file not found: {file_path}", file=sys.stderr)
            return 2
        model = file_path.resolve()
        if args.out:
            out_dir = Path(args.out) / model.stem if several else Path(args.out)
        else:
            out_dir = pths.default_output_dir(model)
        if out_dir.exists() and not out_dir.is_dir():
            print(f"error: output path exists and is not a directory: {out_dir}", file=sys.stderr)
            return 2
        if any(out_dir.resolve() == other.resolve() for _, other, _, _ in jobs):
            print(f"error: two models would share the output folder {out_dir}; rename one", file=sys.stderr)
            return 2
        try:
            brief, is_new = _load_verify_brief(args, model, out_dir)
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        jobs.append((model, out_dir, brief, is_new))

    assembly = None
    if args.assembled:
        from .fits import check_files

        assembly = check_files(args.assembled, jobs[0][2]["clearances"], [*args.slide, *args.turn])
    elif args.slide or args.turn:
        print("error: --slide and --turn need the parts in their assembled position; add --assembled", file=sys.stderr)
        return 2

    limits = {field: jobs[0][2].get(field) for field in BUDGET_FIELDS}
    if any({field: brief.get(field) for field in BUDGET_FIELDS} != limits for _, _, brief, _ in jobs):
        print("error: the pieces have briefs with different budgets; pass one --brief for the whole job", file=sys.stderr)
        return 2

    reports = []
    for index, (model, out_dir, brief, is_new) in enumerate(jobs):
        pths.prepare_output_dir(out_dir)
        if is_new:
            save_brief(brief, out_dir / "brief.json")
        if several:
            # The budget, the fits and the one coupon belong to the whole job, not to each piece.
            brief = {**brief, "quantity": brief["quantity"] * copies[str(model)], **dict.fromkeys(BUDGET_FIELDS), "size_mm": None, "clearances": brief["clearances"] if index == 0 else [], "coupon_requested": brief["coupon_requested"] and index == 0}
        try:
            reports.append(
                verify_model(
                    model,
                    brief,
                    config,
                    out_dir=out_dir,
                    preview=args.preview,
                    renders=args.renders,
                    slice_enabled=not args.no_slice,
                    slicer_backend=args.slicer,
                    timeout=args.timeout,
                    assembly=assembly if index == 0 else None,
                )
            )
        except Exception as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2

    combined = combine_pieces(reports, limits) if several else None
    if combined and all(r.get("slice") and not r["slice"].get("failed") for r in reports):
        try:
            combined["print_file"] = slice_together(
                [model for model, _, brief, _ in jobs for _ in range(brief["quantity"] * copies[str(model)])],
                jobs[0][2],
                config,
                jobs[0][1].with_name("all-pieces"),
                supports=any(r["slice"].get("supports_enabled") for r in reports),
                backend=args.slicer,
                timeout=args.timeout,
            )
        except Exception as exc:
            # Every piece has its own checked print file, so this one is only a convenience.
            combined["print_file_error"] = str(exc)
    if args.json:
        _print_json({"pieces": reports, "combined": combined} if combined else reports[0])
    else:
        texts = [render_summary(report, verbose=args.verbose) for report in reports]
        if combined:
            texts.insert(0, render_combined(combined))
        print("\n\n".join(texts))
    verdict = combined["verdict"] if combined else reports[0]["verdict"]
    if verdict.startswith("FAIL"):
        return 2
    if verdict.startswith("NEEDS SUPPORTS"):
        return 3
    if verdict.startswith("CAUTION"):
        return 1
    return 0


def _slide_arg(text: str) -> dict[str, Any]:
    match = re.fullmatch(r"([^=]+)=([xyzXYZ]):(-?\d+(?:\.\d+)?)", text)
    if not match:
        raise argparse.ArgumentTypeError(f"expected PART=AXIS:MM, such as lid=z:20, got {text!r}")
    return {"kind": "slide", "part": match[1], "axis": match[2].lower(), "amount": float(match[3])}


def _turn_arg(text: str) -> dict[str, Any]:
    number = r"-?\d+(?:\.\d+)?"
    match = re.fullmatch(rf"([^=]+)=([xyzXYZ]):({number})@({number}),({number}),({number})", text)
    if not match:
        raise argparse.ArgumentTypeError(f"expected PART=AXIS:DEGREES@X,Y,Z, such as door=x:110@0,10,5, got {text!r}")
    return {"kind": "turn", "part": match[1], "axis": match[2].lower(), "amount": float(match[3]), "point": [float(match[i]) for i in (4, 5, 6)]}


def _cmd_fit(args: argparse.Namespace) -> int:
    from .brief import load_brief
    from .fits import check_files, render_assembly

    clearances = load_brief(args.brief)["clearances"] if args.brief else []
    result = check_files(args.file, clearances, [*args.slide, *args.turn])
    if args.json:
        _print_json(result)
    else:
        print(render_assembly(result))
        if not result["joints"]:
            print("No joint was measured: name its two parts and the axis in clearances[] of the brief (between, axis).")
    severities = {f["severity"] for f in result["findings"]}
    return 2 if "error" in severities else 1 if severities else 0


def _points_arg(text: str) -> list[tuple[float, float]]:
    try:
        points = [(float(x), float(y)) for x, y in (pair.split(",") for pair in text.split())]
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected points such as '10,40 60,40 60,90', got {text!r}") from exc
    if len(points) < 3:
        raise argparse.ArgumentTypeError("an area needs at least three points")
    return points


def _cmd_trace(args: argparse.Namespace) -> int:
    from . import paths as pths
    from . import trace

    if args.trace_action == "photo":
        result = trace.trace_photo(
            args.photo,
            out=args.out,
            names=args.name,
            thickness_mm=args.thickness,
            round_edge=args.round,
            camera_height_mm=args.camera,
            ruler_mm=args.ruler,
            add=args.add,
            remove=args.remove,
            sensitivity=args.sensitivity,
        )
        if args.json:
            _print_json(result)
            return 0
        for item in result["objects"]:
            print(f"{item['name']}: {item['length_mm']:g} × {item['width_mm']:g} mm → {item['file']}")
        for warning in result["warnings"]:
            print(f"warning: {warning}")
        print(f"Check the red line in {result['picture']}")
        return 0
    out = Path(args.out)
    if out.parent.name == pths.OUTPUT_DIR_NAME:
        pths.prepare_output_dir(out.parent)
    if args.trace_action == "mat":
        written = trace.write_mat(out, args.paper)
    else:
        written = trace.write_fit_sheet(args.outline, out, gaps=args.gap, paper=args.paper)
    print(f"Wrote {written}. Print it at 100 % and measure the 100 mm line")
    return 0


def _cmd_hardware(args: argparse.Namespace) -> int:
    from .hardware import hardware, render_hardware

    if args.json:
        _print_json(hardware())
    else:
        print(render_hardware(args.name))
    return 0


def _cmd_log(args: argparse.Namespace) -> int:
    from . import outcomes
    from .paths import default_output_dir
    from .report import load_previous

    if args.log_action == "add":
        report = None
        if args.file:
            model = Path(args.file).resolve()
            report = load_previous(default_output_dir(model), model)
            if report is None:
                print(f"note: no verify report for {model.name}, so only the workshop's material and nozzle are logged", file=sys.stderr)
        record = outcomes.add_record(
            result=args.result,
            report=report,
            part=args.name or (Path(args.file).stem if args.file and not (report and report["brief"].get("name")) else None),
            problems=args.problem,
            solved=args.solved,
            fix=args.fix,
            fits=args.fit,
            notes=args.notes,
            material=args.material,
            nozzle_mm=args.nozzle,
        )
        if args.json:
            _print_json(record)
        else:
            print(f"Logged print {record['id']}: {record['part'] or 'unnamed'} · {record['conditions']['material']} · {record['result']}")
            for fit in record["fits"]:
                if fit["result"] == "good":
                    print(f"Learned: {fit['gap_mm']:g} mm per side gives a good {fit['kind']} fit with this material and nozzle")
        return 0
    if args.log_action == "remove":
        record = outcomes.remove_record(args.number)
        print(f"Removed print {record['id']} and what was learned from it")
        return 0
    records = outcomes.load_records()
    if args.json:
        _print_json(records)
    else:
        print(outcomes.render_log(records, material=args.material))
    return 0


def _cmd_strength(args: argparse.Namespace) -> int:
    from . import paths as pths
    from .strength import add_strengths, compare_strengths, render_strengths

    copies = Counter(Path(name).resolve() for name in args.file)
    for model in copies:
        if not model.is_file():
            print(f"error: model file not found: {model}", file=sys.stderr)
            return 2
    try:
        results = []
        for model, count in copies.items():
            brief, _ = _load_verify_brief(args, model, pths.default_output_dir(model))
            result = compare_strengths(
                model,
                brief,
                pths.load_config(),
                slice_enabled=not args.no_slice and all(r["basis"] == "sliced" for r, _ in results),
                slicer_backend=args.slicer,
                timeout=args.timeout,
            )
            results.append((result, count))
        result = add_strengths(results)
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        _print_json(result)
    else:
        print(render_strengths(result))
    return 0


def _axis_position_arg(value: str) -> tuple[str, float]:
    axis, _, position = value.partition("=")
    try:
        if axis.lower() in {"x", "y", "z"}:
            return axis.lower(), float(position)
    except ValueError:
        pass
    raise argparse.ArgumentTypeError(f"must look like x=20, got {value!r}")


def _named_file_arg(value: str) -> tuple[str, str]:
    name, separator, path = value.partition("=")
    return (name, path) if separator and name and path else (Path(value).stem, value)


def _cmd_preview(args: argparse.Namespace) -> int:
    from . import paths as pths
    from .draft import NOTICE, Idea, draw_draft, draw_ideas
    from .printability import describe

    models = [Path(f).resolve() for f in args.file]
    around = dict(args.around)
    for model in (*models, *map(Path, around.values())):
        if not model.is_file():
            print(f"error: model file not found: {model}", file=sys.stderr)
            return 2
    if args.label and len(args.label) != len(models):
        print(f"error: {len(models)} files need {len(models)} --label values, got {len(args.label)}", file=sys.stderr)
        return 2
    labels = args.label or [m.stem for m in models]
    several = len(models) > 1
    default = models[0].with_name("ideas.stl") if several else models[0]
    folder = Path(args.out) if args.out else pths.default_output_dir(default)
    try:
        if several:
            if args.cut:
                raise ValueError("--cut works with one file; draw the chosen idea on its own")
            ideas = [Idea(label, model, around=around) for label, model in zip(labels, models)]
            result = draw_ideas(folder, ideas, title=args.title or "Ideas", front=args.front, view=args.view)
        else:
            result = draw_draft(
                folder,
                models[0],
                title=args.title or labels[0],
                around=around,
                cut=args.cut,
                front=args.front,
                view=args.view,
            )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        _print_json(result)
    else:
        print(f"{NOTICE}: {result['jpg']}")
        if result.get("html"):
            print(f"3D view: {result['html']}")
        ratings = result["printing"] if several else {labels[0]: result["printing"]}
        for name, rating in ratings.items():
            print(f"{name}: {describe(rating)}" + "".join(f"\n  - {reason}" for reason in rating["reasons"]))
        for warning in result["warnings"]:
            print(f"Check: {warning}")
    return 0


def _cmd_coupon(args: argparse.Namespace) -> int:
    from .coupon import generate_coupon

    info = generate_coupon(args.out, include_overhangs=not args.no_overhangs)
    if args.json:
        _print_json(info)
    else:
        print(f"Wrote coupon: {info['file']} ({info['size_mm']} mm, watertight={info['watertight']})")
        print(f"Legend: {info['sidecar']}")
        for line in info["instructions"]:
            print(f"  - {line}")
    return 0


def _cmd_lighten(args: argparse.Namespace) -> int:
    from .data import use_case_info
    from .lightweight import voronoi_lighten
    from .rules import print_settings

    brief = None
    if args.brief:
        from . import paths as pths
        from .brief import apply_config_defaults, load_brief

        brief = apply_config_defaults(load_brief(args.brief), pths.load_config())
    shape = args.shape or (brief.get("cutout_shape") if brief else None) or "organic"
    target = args.target_reduction
    max_red = args.max_reduction
    strut = args.strut_mm
    margin = args.margin_mm
    cell = args.cell_mm
    style_arg = args.style
    explicit_target = target is not None
    skeleton_mode = style_arg == "skeleton" or (
        style_arg == "auto" and explicit_target and float(target) > 0.35
    )
    if brief is not None:
        preset = use_case_info(brief["use_case"])
        min_wall = float(preset.get("min_wall_mm", 1.2))
        sturdy = brief["use_case"] in {
            "dirty-workshop",
            "mechanical-load",
            "outdoor",
            "child-toy",
            "food-contact",
        }
    else:
        preset = use_case_info(None)
        min_wall = 1.2
        sturdy = True
    if skeleton_mode:
        # Topology-like organic rib network for large reductions: bigger cells,
        # thicker struts/border and a higher cap, still biased to stability.
        default_target = 0.50
        default_max = 0.65
        if target is None:
            target = default_target
        if max_red is None:
            max_red = min(0.75, max(default_max, float(target) + 0.10))
        if strut is None:
            strut = max(2.8, min_wall * 1.75)
        if margin is None:
            margin = max(3.0, min_wall * 1.9)
        if cell is None:
            cell = 16.0
    else:
        default_target = 0.20 if (brief is not None and sturdy) else 0.25
        default_max = 0.30 if (brief is not None and sturdy) else 0.35
        if target is None:
            target = default_target
        if max_red is None:
            max_red = default_max
        if strut is None:
            strut = max(2.4, min_wall * 1.5)
        if margin is None:
            margin = max(2.5, min_wall * 2.0)
        if cell is None:
            cell = 12.0
    perimeters, infill_pct = print_settings(brief or {}, preset)
    info = voronoi_lighten(
        args.input,
        args.out,
        axis=args.axis,
        target_reduction=target,
        max_reduction=max_red,
        strut_mm=strut,
        margin_mm=margin,
        cell_mm=cell,
        seed=args.seed,
        min_cut_area_mm2=args.min_cut_area,
        symmetry=args.symmetry,
        shape=shape,
        style=style_arg,
        perimeters=perimeters,
        infill_pct=infill_pct,
        nozzle_mm=float(brief["nozzle_mm"]) if brief else 0.4,
        material=(brief.get("material") if brief else None) or "pla",
        allow_no_saving=args.allow_no_saving,
    )
    if brief is not None:
        info["brief_use_case"] = brief["use_case"]
        if not brief.get("minimize_material"):
            info["warnings"].append(
                "brief.minimize_material is false: only use geometric lightweighting if the user confirmed they want minimum material."
            )
    if args.json:
        _print_json(info)
    else:
        print(
            f"Lightened {info['input']} -> {info['output']}: removed "
            f"{info['removed_fraction'] * 100:.1f}% volume "
            f"({info['baseline_volume_mm3']} -> {info['lightened_volume_mm3']} mm³), "
            f"{info['cutouts_applied']}/{info['cutouts_available']} cutouts, watertight={info['watertight']}"
        )
        print(
            f"Settings: shape={info['cutout_shape']} style={info['style']} axis={info['axis']} "
            f"symmetry={info['symmetry_requested']} "
            f"(detected axes={info['symmetry_detected_axes']}, used={info['symmetry_axes']}), "
            f"target={info['target_reduction']:.0%} max={info['max_reduction']:.0%}, "
            f"strut={info['strut_mm']} mm, margin={info['margin_mm']} mm, cell={info['cell_mm']} mm"
        )
        estimate = info.get("estimated_print")
        if estimate and info["cutouts_applied"]:
            print(f"Estimated print: {estimate['baseline_g']:g} g -> {estimate['lightened_g']:g} g; slice both to confirm")
        if info.get("reason"):
            print(f"Note: {info['reason']}")
        for warning in info.get("warnings", []):
            print(f"Warning: {warning}")
    return 0


def _cmd_calibrate(args: argparse.Namespace) -> int:
    from . import paths as pths
    from .coupon import record_calibration

    if args.calibrate_action == "show":
        cfg = pths.load_config()
        data = cfg.get("calibration", {})
        if args.json:
            _print_json(data)
        else:
            print(json.dumps(data, indent=2))
        return 0
    cfg = pths.load_config()
    updated = record_calibration(
        cfg,
        clearance_kind=args.clearance_kind,
        measured_mm=args.measured_mm,
        shrinkage_pct=args.shrinkage_pct,
        max_overhang_deg=args.max_overhang_deg,
        flow_multiplier=args.flow_multiplier,
        notes=args.notes,
        material=args.material,
        use_case=args.use_case,
        nozzle_mm=args.nozzle,
    )
    path = pths.save_config(updated)
    result = {"saved": str(path), "calibration": updated["calibration"]}
    if args.json:
        _print_json(result)
    else:
        print(f"Saved calibration to {path}")
        print(json.dumps(updated["calibration"], indent=2))
    return 0


def _cmd_mesh(args: argparse.Namespace) -> int:
    if args.mesh_action == "transform":
        from .mesh_ops import transform_mesh

        rot = tuple(float(x) for x in args.rotate.split(",")) if args.rotate else None
        trans = tuple(float(x) for x in args.translate.split(",")) if args.translate else None
        result = transform_mesh(
            args.input,
            args.out,
            scale=args.scale,
            rotate_xyz_deg=rot,
            translate_xyz=trans,
            seat=not args.no_seat,
            orient=args.orient,
        )
    elif args.mesh_action == "boolean":
        from .mesh_ops import boolean_mesh

        result = boolean_mesh(args.base, args.other, args.out, op=args.op, seat=not args.no_seat)
    elif args.mesh_action == "orient":
        from .mesh_ops import transform_mesh

        result = transform_mesh(args.input, args.out, orient=args.index)
    else:
        return 2
    if args.json:
        _print_json(result)
    else:
        print(f"Wrote {result['output']} · extents {result['extents_mm']} mm")
    return 0


def _add_motion_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--slide", action="append", type=_slide_arg, default=[], metavar="PART=AXIS:MM", help="Try to slide a part from its assembled position, e.g. lid=z:20; repeatable")
    parser.add_argument("--turn", action="append", type=_turn_arg, default=[], metavar="PART=AXIS:DEG@X,Y,Z", help="Try to turn a part around an axis through a point, e.g. door=x:110@0,10,5; repeatable")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="3dps", description="Shared engine for 3D-printing agent skills.")
    parser.add_argument("--version", action="version", version=f"3dps {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("presets", help="List use-case presets and material properties.")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_presets)

    p = sub.add_parser("setup", help="Detect/configure slicers and presets.")
    setup_sub = p.add_subparsers(dest="setup_action", required=True)
    q = setup_sub.add_parser("detect", help="Detect installed slicers and profile roots.")
    q.add_argument("--json", action="store_true")
    q.set_defaults(func=_cmd_setup)
    q = setup_sub.add_parser("configure", help="Select real slicer presets and save workshop config.")
    q.add_argument("--backend", help="bambu-studio | orcaslicer | prusaslicer")
    q.add_argument("--printer", help="Printer model name as shown in the slicer")
    q.add_argument("--nozzle", type=float, default=0.4)
    q.add_argument("--layer-height", type=float, default=0.2)
    q.add_argument("--material", default="pla")
    q.add_argument("--machine-preset")
    q.add_argument("--process-preset")
    q.add_argument("--filament-preset")
    q.add_argument("--bed-type", help="Slicer build-plate type (Bambu/Orca), e.g. 'Textured PEI Plate'")
    q.add_argument("--json", action="store_true")
    q.set_defaults(func=_cmd_setup)
    q = setup_sub.add_parser("preferences", help="Show or save how improvements are applied and whether the printer is enclosed.")
    q.add_argument("--improvements", choices=IMPROVEMENT_MODES, help="ask: user picks each fix; auto: agent applies safe fixes")
    q.add_argument("--enclosure", choices=["yes", "no"], help="Whether the printer has an enclosure (matters for ABS, ASA, PA and PC)")
    q.add_argument("--json", action="store_true")
    q.set_defaults(func=_cmd_setup)
    q = setup_sub.add_parser("presets", help="List available slicer presets (machine/process/filament).")
    q.add_argument("--backend", default="bambu-studio")
    q.add_argument("--kind", choices=["machine", "process", "filament"])
    q.add_argument("--match")
    q.add_argument("--limit", type=_positive_int_arg, default=25)
    q.add_argument("--json", action="store_true")
    q.set_defaults(func=_cmd_setup)

    p = sub.add_parser("doctor", help="Check environment, deps, slicers and config.")
    p.add_argument("--require", metavar="VERSION", help="Fail when this engine is older than the version a skill needs")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_doctor)

    p = sub.add_parser("init-job", help="Create a print job folder with brief.json and a parametric part.py.")
    p.add_argument("slug")
    p.add_argument("--out", help="Job folder (default: ./print-jobs/<slug>)")
    p.add_argument("--use-case", default="household")
    p.add_argument("--material", default=None)
    p.add_argument("--environment", default="indoor")
    p.add_argument("--strength", choices=list(STRENGTHS), help="The user's choice of walls and infill (default: from the use case)")
    p.add_argument("--minimize-material", action="store_true", help="Ask/design for minimum material with symmetrical cut-outs")
    p.add_argument("--cutout-shape", type=_cutout_shape_arg, metavar="{organic,hexagon,circle,square}", default=None)
    p.add_argument("--description")
    p.add_argument("--force", action="store_true", help="Rewrite brief.json for an existing job (existing part.py is preserved)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_init_job)

    p = sub.add_parser("verify", help="Verify printability: static checks, use-case rules, optional slicing.")
    p.add_argument("file", nargs="+", help="STL, 3MF, OBJ, PLY or STEP file; pass all pieces of a split part to check them together, and a piece twice when it is printed twice")
    p.add_argument("--brief", help="print-brief.json path")
    p.add_argument("--out", help="Output folder (default: <file-dir>/3dps-output/<stem>/, git-ignored)")
    p.add_argument("--preview", action=argparse.BooleanOptionalAction, default=False, help="Also write preview.svg")
    p.add_argument("--renders", action=argparse.BooleanOptionalAction, default=True, help="Draw changes.jpg/.svg comparing the versions of the part")
    p.add_argument("--no-slice", action="store_true", help="Static checks only (never upgrades to READY)")
    p.add_argument("--slicer", help="bambu-studio | orcaslicer | prusaslicer | auto")
    p.add_argument("--timeout", type=_positive_int_arg, default=180)
    p.add_argument("--use-case")
    p.add_argument("--material")
    p.add_argument("--printer")
    p.add_argument("--strength", choices=list(STRENGTHS), help="Override the brief's strength for this run")
    p.add_argument("--assembled", nargs="+", metavar="FILE", default=[], help="All parts placed as they will be assembled: measures the declared fits and looks for collisions")
    _add_motion_args(p)
    p.add_argument("--json", action="store_true")
    p.add_argument("--verbose", action="store_true")
    p.set_defaults(func=_cmd_verify)

    p = sub.add_parser("fit", help="Measure the gaps between parts that are placed as assembled, and try their movements.")
    p.add_argument("file", nargs="+", help="One STL or STEP file per part, all in the assembled position; the file name is the part's name")
    p.add_argument("--brief", help="brief.json whose clearances name their parts (between) and direction (axis)")
    _add_motion_args(p)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_fit)

    p = sub.add_parser("trace", help="Trace the outline of a real object from a photo on a printed sheet.")
    trace_sub = p.add_subparsers(dest="trace_action", required=True)
    q = trace_sub.add_parser("mat", help="Write the sheet to print and photograph.")
    q.add_argument("--paper", choices=["a4", "letter", "a3", "tabloid"], default="a4")
    q.add_argument("--out", default="3dps-output/trace-sheet.pdf")
    q.set_defaults(func=_cmd_trace)
    q = trace_sub.add_parser("photo", help="Turn a photo of objects on the sheet into outline files.")
    q.add_argument("photo", help="JPG or PNG, straight from the camera: it holds the focal length")
    q.add_argument("--name", action="append", help="Name per object, from left to right; repeat once per object")
    q.add_argument("--thickness", type=float, metavar="MM", help="How thick the objects are as they lie there; corrects their size")
    q.add_argument("--round", action="store_true", help="The sides are round, like a handle or a bottle, and not upright")
    q.add_argument("--camera", type=float, metavar="MM", help="Distance from the sheet to the camera, when the photo does not hold it")
    q.add_argument("--ruler", type=float, default=100.0, metavar="MM", help="Measured length of the 100 mm line on the printed sheet")
    q.add_argument("--add", action="append", type=_points_arg, metavar="'X,Y X,Y X,Y'", help="Area that belongs to an object, in mm from the grid of the picture; repeatable")
    q.add_argument("--remove", action="append", type=_points_arg, metavar="'X,Y X,Y X,Y'", help="Area that does not, such as a shadow; repeatable")
    q.add_argument("--sensitivity", type=float, default=25.0, help="Lower finds lighter objects, higher ignores more shadow (default 25)")
    q.add_argument("--out", help="Folder for the outline files (default: beside the photo)")
    q.add_argument("--json", action="store_true")
    q.set_defaults(func=_cmd_trace)
    q = trace_sub.add_parser("sheet", help="Write outlines at true size, to try the object on paper first.")
    q.add_argument("outline", nargs="+", help="*.outline.json from `3dps trace photo`")
    q.add_argument("--gap", action="append", type=float, metavar="MM", help="Gap to draw around the object; repeatable (default 0.5 and 1)")
    q.add_argument("--paper", choices=["a4", "letter", "a3", "tabloid"], default="a4")
    q.add_argument("--out", default="3dps-output/fit-sheet.pdf")
    q.set_defaults(func=_cmd_trace)

    p = sub.add_parser("hardware", help="Hole and pocket sizes for screws, nuts, heat-set inserts and bearings.")
    p.add_argument("name", nargs="?", help="Such as M3 or 608 (default: all)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_hardware)

    p = sub.add_parser("log", help="Log how prints turned out; later checks learn from it. Stays on this computer.")
    log_sub = p.add_subparsers(dest="log_action", required=True)
    q = log_sub.add_parser("add", help="Add a finished print.")
    q.add_argument("file", nargs="?", help="The model that was printed; its last verify report supplies the settings")
    q.add_argument("--result", required=True, choices=outcomes.RESULTS)
    q.add_argument("--problem", action="append", choices=list(outcomes.PROBLEMS), help="What went wrong; repeatable")
    q.add_argument("--solved", action="append", choices=list(outcomes.PROBLEMS), help="An earlier problem that did not come back; needs --fix")
    q.add_argument("--fix", help="What was changed and helped")
    q.add_argument("--fit", action="append", metavar="NAME=RESULT", help="How a fit turned out: good, tight or loose. NAME is a fit from the brief, or KIND:GAP such as sliding:0.25")
    q.add_argument("--notes")
    q.add_argument("--name", help="Name of the part")
    q.add_argument("--material", help="Material that was really used, when it differs")
    q.add_argument("--nozzle", type=float)
    q.add_argument("--json", action="store_true")
    q.set_defaults(func=_cmd_log)
    q = log_sub.add_parser("show", help="What worked so far, and the latest prints.")
    q.add_argument("--material")
    q.add_argument("--json", action="store_true")
    q.set_defaults(func=_cmd_log)
    q = log_sub.add_parser("remove", help="Remove a print and what was learned from it.")
    q.add_argument("number", type=int)
    q.set_defaults(func=_cmd_log)

    p = sub.add_parser("strength", help="Slice the part at light, normal and strong and compare grams and time.")
    p.add_argument("file", nargs="+", help="STL, 3MF, OBJ, PLY or STEP file; pass all pieces for their sum, and a piece twice when it is printed twice")
    p.add_argument("--brief", help="print-brief.json path")
    p.add_argument("--no-slice", action="store_true", help="Rough estimates only")
    p.add_argument("--slicer", help="bambu-studio | orcaslicer | prusaslicer | auto")
    p.add_argument("--timeout", type=_positive_int_arg, default=180)
    p.add_argument("--use-case")
    p.add_argument("--material")
    p.add_argument("--printer")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_strength, strength=None, out=None)

    p = sub.add_parser("preview", help="Draw rough geometry for draft approval, without running any check.")
    p.add_argument("file", nargs="+", help="STL, 3MF, OBJ, PLY or STEP file; 2 to 4 files are compared side by side")
    p.add_argument("--label", action="append", help="Name for a file; repeat once per file")
    p.add_argument("--with", dest="around", action="append", type=_named_file_arg, default=[], metavar="NAME=FILE", help="Stand-in for something the part is used with; repeatable")
    p.add_argument("--cut", type=_axis_position_arg, metavar="AXIS=MM", help="Also show the part cut open, e.g. x=20")
    p.add_argument("--front", choices=FRONTS, default="-y", help="Side the user looks at (default -y); write --front=-x for negative axes")
    p.add_argument("--view", choices=list(VIEWS), default="above", help="below: from underneath, for parts under a desk or shelf; top or straight: for flat things")
    p.add_argument("--out", help="Output folder (default: <file-dir>/3dps-output/<stem>/, or .../ideas/ for several files; git-ignored)")
    p.add_argument("--title")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_preview)

    p = sub.add_parser("coupon", help="Generate a calibration/test coupon STL.")
    p.add_argument("--out", default="3dps-output/coupon.stl", help="Default: ./3dps-output/coupon.stl (git-ignored)")
    p.add_argument("--no-overhangs", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_coupon)

    p = sub.add_parser(
        "lighten",
        help="Add symmetrical Voronoi-style cut-outs to a solid STL with stability limits (geometry lightweighting).",
    )
    p.add_argument("input", help="Watertight input STL/3MF/OBJ/PLY")
    p.add_argument("-o", "--out", required=True, help="Output STL path (must differ from input)")
    p.add_argument("--brief", help="print-brief.json; derives sturdier defaults and checks minimize_material")
    p.add_argument("--axis", choices=["x", "y", "z"], default="z", help="Cut-out axis (default z = vertical support-free holes)")
    p.add_argument("--target-reduction", type=float, default=None, help="Target volume reduction fraction, e.g. 0.20")
    p.add_argument("--max-reduction", type=float, default=None, help="Hard cap on volume reduction fraction (max 0.75)")
    p.add_argument("--strut-mm", type=float, default=None, help="Minimum strut width between holes (default >=2.4 mm)")
    p.add_argument("--margin-mm", type=float, default=None, help="Solid border kept around the footprint")
    p.add_argument("--cell-mm", type=float, default=None, help="Approximate cell size (default 12 cells, 16 skeleton)")
    p.add_argument("--min-cut-area", type=float, default=8.0, help="Skip cut-outs smaller than this area (mm²)")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--shape", type=_cutout_shape_arg, metavar="{organic,hexagon,circle,square}", default=None, help="Cut-out shape (default: brief cutout_shape or organic/Voronoi)")
    p.add_argument(
        "--style",
        choices=["auto", "cells", "skeleton"],
        default="auto",
        help="cells = isolated cut-outs; skeleton = organic rib network for large reductions (topology-like, heuristic); auto picks skeleton when target > 0.35",
    )
    p.add_argument("--allow-no-saving", action="store_true", help="Keep the cut-outs for looks even when the print would not use clearly less plastic")
    p.add_argument("--symmetry", choices=["auto", "xy", "x", "y", "none"], default="auto", help="Mirror pattern symmetry when the footprint allows")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_lighten)

    p = sub.add_parser("calibrate", help="Show or record calibration measurements.")
    cal_sub = p.add_subparsers(dest="calibrate_action", required=True)
    q = cal_sub.add_parser("show")
    q.add_argument("--json", action="store_true")
    q.set_defaults(func=_cmd_calibrate)
    q = cal_sub.add_parser("record")
    q.add_argument("--clearance-kind", choices=["press", "snug", "removable", "sliding", "rotating"])
    q.add_argument("--clearance-mm", "--measured-mm", dest="measured_mm", type=float, help="Per-side clearance of the coupon socket that gives this fit")
    q.add_argument("--shrinkage-pct", type=float)
    q.add_argument("--max-overhang-deg", type=float)
    q.add_argument("--flow-multiplier", type=float)
    q.add_argument("--notes")
    q.add_argument("--material", help="Material the values belong to (default: workshop material)")
    q.add_argument("--nozzle", type=float, help="Nozzle the values belong to (default: workshop nozzle)")
    q.add_argument("--use-case")
    q.add_argument("--json", action="store_true")
    q.set_defaults(func=_cmd_calibrate)

    p = sub.add_parser("mesh", help="Light STL operations (transform, boolean, orient).")
    mesh_sub = p.add_subparsers(dest="mesh_action", required=True)
    q = mesh_sub.add_parser("transform")
    q.add_argument("input")
    q.add_argument("-o", "--out", required=True)
    q.add_argument("--scale", type=float)
    q.add_argument("--rotate", help="X,Y,Z degrees")
    q.add_argument("--translate", help="X,Y,Z mm")
    q.add_argument("--orient", type=int, help="Apply orientation candidate index")
    q.add_argument("--no-seat", action="store_true")
    q.add_argument("--json", action="store_true")
    q.set_defaults(func=_cmd_mesh)
    q = mesh_sub.add_parser("orient")
    q.add_argument("input")
    q.add_argument("-o", "--out", required=True)
    q.add_argument("--index", type=int, default=0)
    q.add_argument("--json", action="store_true")
    q.set_defaults(func=_cmd_mesh)
    q = mesh_sub.add_parser("boolean")
    q.add_argument("base")
    q.add_argument("other")
    q.add_argument("-o", "--out", required=True)
    q.add_argument("--op", choices=["union", "difference", "intersection"], default="union")
    q.add_argument("--no-seat", action="store_true")
    q.add_argument("--json", action="store_true")
    q.set_defaults(func=_cmd_mesh)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        return int(code) if isinstance(code, int) else 2
    from .paths import config_problem

    problem = config_problem()
    if problem and args.command != "doctor":
        print(f"warning: {problem}", file=sys.stderr)
    try:
        return int(args.func(args) or 0)
    except SystemExit:
        raise
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
