"""Command-line interface for the shared 3dps engine."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from . import __version__


def _positive_int_arg(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"must be a positive integer, got {value!r}") from exc
    if number < 1:
        raise argparse.ArgumentTypeError(f"must be a positive integer, got {value!r}")
    return number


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
    from .setup_logic import doctor

    data = doctor()
    if args.json:
        _print_json(data)
    else:
        print(
            f"Engine: {'OK' if data['ok'] else 'INCOMPLETE'} · "
            f"sliced-ready: {data.get('sliced_ready', data['fully_configured'])} · "
            f"fully configured: {data['fully_configured']}"
        )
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


def _cmd_verify(args: argparse.Namespace) -> int:
    from . import paths as pths
    from .brief import load_brief, normalize_brief, save_brief
    from .verify import verify_model

    config = pths.load_config()
    file_path = Path(args.file)
    if not file_path.is_file():
        print(f"error: model file not found: {file_path}", file=sys.stderr)
        return 2
    resolved_input = file_path.resolve()
    out_dir = Path(args.out) if args.out else resolved_input.parent / f"{resolved_input.stem}.verify"
    if out_dir.exists() and not out_dir.is_dir():
        print(f"error: output path exists and is not a directory: {out_dir}", file=sys.stderr)
        return 2

    brief_supplied = bool(args.brief)
    discovered: Path | None = None
    try:
        if brief_supplied:
            brief = load_brief(args.brief)
        else:
            candidates = [resolved_input.parent / "brief.json", out_dir / "brief.json"]
            existing = next((c for c in candidates if c.is_file()), None)
            if existing is not None:
                brief = load_brief(existing)
                discovered = existing
            else:
                raw: dict[str, Any] = {"name": resolved_input.stem}
                if args.use_case:
                    raw["use_case"] = args.use_case
                if args.material:
                    raw["material"] = args.material
                if args.printer:
                    raw["printer"] = args.printer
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
        if args.use_case or args.material or args.printer:
            brief = normalize_brief(brief)
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    out_dir.mkdir(parents=True, exist_ok=True)
    if not brief_supplied and discovered is None:
        save_brief(brief, out_dir / "brief.json")

    try:
        report = verify_model(
            resolved_input,
            brief,
            config,
            out_dir=out_dir,
            preview=not args.no_preview,
            slice_enabled=not args.no_slice,
            slicer_backend=args.slicer,
            timeout=args.timeout,
        )
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    verdict = report["verdict"]
    if args.json:
        _print_json(report)
    else:
        print(f"Verdict: {verdict}")
        print(f"File: {report['file']}")
        print(f"Material: {report['material']} · use case: {report['brief']['use_case']}")
        counts = report["counts"]
        print(
            f"Findings: {counts['errors']} error(s), {counts['warnings']} warning(s), "
            f"{counts['gates']} safety gate(s), {counts['info']} note(s)"
        )
        order = {"error": 0, "gate": 1, "warning": 2, "info": 3}
        for f in sorted(report["findings"], key=lambda x: order.get(x["severity"], 9)):
            if f["severity"] == "info" and not args.verbose:
                continue
            print(f"  [{f['severity'].upper()}] {f['id']}: {f['message']}")
            if f.get("fix"):
                print(f"    fix: {f['fix']}")
        mr = report.get("material_report", {})
        est = mr.get("estimated", {})
        print(
            f"Estimated material (decisions): {est.get('total_g')} g "
            f"(part {est.get('part_g')} g, supports {est.get('support_g')} g, coupon {est.get('coupon_g')} g), "
            f"time ~{est.get('time_min')} min [heuristic]"
        )
        if mr.get("sliced"):
            sl = mr["sliced"]
            print(
                f"Sliced (per copy): {sl.get('total_g')} g, {sl.get('time_min')} min · "
                f"job total: {sl.get('job_total_g')} g, {sl.get('job_time_min')} min "
                f"(quantity {sl.get('quantity')}, coupon {sl.get('coupon_g')} g; supports={sl.get('supports_enabled')})"
            )
        if report.get("slice_attempt") and not report["slice_attempt"].get("available", True):
            print(f"Slicer: {report['slice_attempt'].get('error')}")
        if report.get("coupon", {}).get("recommended"):
            print("Test coupon recommended: " + "; ".join(report["coupon"].get("reasons", [])[:2]))
        print(f"Reports: {report['reports']['markdown']} · {report['reports']['json']}")
        if report.get("preview"):
            print(f"Preview: {report['preview']}")
    if verdict.startswith("FAIL"):
        return 2
    if verdict.startswith("CAUTION"):
        return 1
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
    q.add_argument("--printer", help="Printer model name, e.g. 'Bambu Lab P1S'")
    q.add_argument("--nozzle", type=float, default=0.4)
    q.add_argument("--layer-height", type=float, default=0.2)
    q.add_argument("--material", default="pla")
    q.add_argument("--machine-preset")
    q.add_argument("--process-preset")
    q.add_argument("--filament-preset")
    q.add_argument("--bed-type", help="Slicer build-plate type (Bambu/Orca), e.g. 'Textured PEI Plate'")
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
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_doctor)

    p = sub.add_parser("init-job", help="Create a print job folder with brief.json and a parametric part.py.")
    p.add_argument("slug")
    p.add_argument("--out", help="Job folder (default: ./print-jobs/<slug>)")
    p.add_argument("--use-case", default="household")
    p.add_argument("--material", default=None)
    p.add_argument("--environment", default="indoor")
    p.add_argument("--description")
    p.add_argument("--force", action="store_true", help="Rewrite brief.json for an existing job (existing part.py is preserved)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_init_job)

    p = sub.add_parser("verify", help="Verify printability: static checks, use-case rules, optional slicing.")
    p.add_argument("file", help="STL, 3MF, OBJ, PLY or STEP file")
    p.add_argument("--brief", help="print-brief.json path")
    p.add_argument("--out", help="Output folder (default: <file-dir>/<stem>.verify/)")
    p.add_argument("--no-preview", action="store_true")
    p.add_argument("--no-slice", action="store_true", help="Static checks only (never upgrades to READY)")
    p.add_argument("--slicer", help="bambu-studio | orcaslicer | prusaslicer | auto")
    p.add_argument("--timeout", type=_positive_int_arg, default=180)
    p.add_argument("--use-case")
    p.add_argument("--material")
    p.add_argument("--printer")
    p.add_argument("--json", action="store_true")
    p.add_argument("--verbose", action="store_true")
    p.set_defaults(func=_cmd_verify)

    p = sub.add_parser("coupon", help="Generate a calibration/test coupon STL.")
    p.add_argument("--out", required=True)
    p.add_argument("--no-overhangs", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_coupon)

    p = sub.add_parser("calibrate", help="Show or record calibration measurements.")
    cal_sub = p.add_subparsers(dest="calibrate_action", required=True)
    q = cal_sub.add_parser("show")
    q.add_argument("--json", action="store_true")
    q.set_defaults(func=_cmd_calibrate)
    q = cal_sub.add_parser("record")
    q.add_argument("--clearance-kind", choices=["press", "snug", "removable", "sliding", "rotating"])
    q.add_argument("--measured-mm", type=float)
    q.add_argument("--shrinkage-pct", type=float)
    q.add_argument("--max-overhang-deg", type=float)
    q.add_argument("--flow-multiplier", type=float)
    q.add_argument("--notes")
    q.add_argument("--material")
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
    try:
        return int(args.func(args) or 0)
    except SystemExit:
        raise
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
