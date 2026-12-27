"""Command-line interface (spec Section 16.1, current-build subset)."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from . import __version__
from . import annotations as ann
from .diagnostics import Severity, DaPonteError
from .source import named, source_files
from .driver import CheckResult, check_file, check_text, evaluate, is_public
from .evaluator import OptVal, Q, RecordVal, ResVal, Vec3, fmt_value, tolerance_lines


def _print_diags(result: CheckResult) -> None:
    for d in result.diags:
        print(d.render(), file=sys.stderr)
        print(file=sys.stderr)
    errors = sum(1 for d in result.diags if d.severity is Severity.ERROR)
    warnings = sum(1 for d in result.diags if d.severity is Severity.WARNING)
    if errors or warnings:
        print(f"{errors} error(s), {warnings} warning(s)", file=sys.stderr)


def _package_file(args) -> int:
    """A folder given to `daponte check` or `daponte eval` (the current one when none is given) means its package's entry,
    as for `daponte test` and `daponte build`: args.path becomes that file. 0, or 1 when there is no entry."""
    if args.path == "-" or not Path(args.path).is_dir():
        return 0
    entry, _, code = _entry_for(argparse.Namespace(path=args.path, target=None))
    if entry is None:
        return code or 1
    args.path = str(entry)
    return 0


def cmd_check(args) -> int:
    if _package_file(args):
        return 1
    if args.path != "-" and args.format == "text" and _native_eval_wanted(args):
        got = _native_check(args.path)
        if got is not None:
            sys.stderr.write(got.errors)
            sys.stdout.write(got.out)
            return got.code
    if args.path == "-":
        text = sys.stdin.buffer.read().decode("utf-8")
        result = check_text(text, args.name or "<stdin>")
    else:
        result = check_file(args.path)
    if args.format == "json":
        # Editor integration: also evaluate, so numeric errors (e.g. division by zero) show up.
        if result.ok:
            evaluate(result)
        print(json.dumps({"diagnostics": [_diag_json(d) for d in result.diags]}))
        return 0
    _print_diags(result)
    if result.ok:
        print(f"ok: {args.path}")
    return 0 if result.ok else 1


def _native_check(path: str):
    """`daponte check` by the checker written in Da Ponte (roadmap item 178), or None when the native compiler cannot
    be built here."""
    from . import native

    try:
        got = native.check(Path(path), path)
    except (native.NativeUnavailable, native.NotCompiled):
        return None
    return got if got.code in (0, 1) else None


def _diag_json(d) -> dict:
    out = {"code": d.code, "severity": d.severity.value, "message": d.message,
           "file": d.span.source.name if d.span is not None else None,
           "help": d.help, "notes": d.notes, "range": None, "related": []}
    if d.span is not None:
        out["range"] = _range(d.span)
    for span, label in d.secondary:
        out["related"].append({"range": _range(span), "message": label})
    return out


def _range(span) -> dict:
    """0-based line/character range, as editors expect."""
    sl, sc = span.source.line_col(span.start)
    el, ec = span.source.line_col(max(span.start, span.end))
    return {"start": [sl - 1, sc - 1], "end": [el - 1, ec - 1]}


def cmd_eval(args) -> int:
    if _package_file(args):
        return 1
    if getattr(args, "monte_carlo", 0) < 0:
        print("error: --monte-carlo needs at least one sample (0 leaves it out)", file=sys.stderr)
        return 1
    if _native_eval_wanted(args):
        got = _native_eval(args)
        if got is not None:
            sys.stderr.write(got.errors)  # the source's diagnostics, written as `daponte check` writes them
            sys.stdout.write(got.out)
            return 0 if got.code == 0 else 1
    result = check_file(args.path)
    ev = evaluate(result)
    _print_diags(result)
    if not ev.ok:
        return 1
    from . import provenance

    sources = ev.evaluator.sources  # type: ignore[union-attr]
    rows = []
    mc: dict[str, object] = {}
    for sym, v in ev.values:
        if args.all or (is_public(sym) and result.in_entry(sym)):
            flat = _flatten(sym.qualified, v)
            data = provenance.summary(provenance.sources_of(result.checker, sym))  # type: ignore[arg-type]
            rows.extend((name, val, data if i == len(flat) - 1 else "") for i, (name, val) in enumerate(flat))
            if args.monte_carlo and any(isinstance(x, Q) and _reportable(x, sources) for _, x in flat):
                mc.update(_monte_carlo(result.checker, sym, flat, args))
    if not rows:
        print("(no exported constants; use --all to show private ones)")
    width = max((len(name) for name, _, _ in rows), default=0)
    for name, v, data in rows:
        print(f"{name:<{width}} = {fmt_value(v)}")
        if isinstance(v, Q) and _reportable(v, sources):
            for line in tolerance_lines(v, sources, mc.get(name)):
                print(f"{'':<{width}}   {line}")
        if data:
            print(f"{'':<{width}}   data: {data}")
    return 0


def _native_eval_wanted(args) -> bool:
    """The evaluator written in Da Ponte (roadmap item 178m) works out `daponte eval` unless --python or
    DAPONTE_EVAL=python asks for the Python one."""
    import os

    return not getattr(args, "python", False) and os.environ.get("DAPONTE_EVAL", "") != "python"


def _native_eval(args):
    """What the evaluator written in Da Ponte wrote for the source (its constants, or the source's diagnostics when it
    does not check: exit 5), or None to leave it to Python: when the native compiler cannot be built here, when it
    leaves the source to the Python loader or refuses an operation by name (exit 3). An error that stops the
    constants (exit 1) is rendered by the compiler written in Da Ponte, with its source lines and help."""
    from . import native

    try:
        carlo = (["--monte-carlo", str(args.monte_carlo), "--seed", str(args.seed), "--distribution", args.distribution]
                 if getattr(args, "monte_carlo", 0) else [])
        got = native.evaluate(Path(args.path), args.all, log=lambda m: print(m, file=sys.stderr), name=args.path, middle=carlo)
    except (native.NativeUnavailable, native.NotCompiled):
        return None
    return got if got.code in (0, 1, 5) else None


def _monte_carlo(checker, sym, flat, args) -> dict:
    """Sample `sym` and return montecarlo.Stats per flattened row name."""
    from . import montecarlo

    values, errors = montecarlo.run(checker, sym, args.monte_carlo, args.seed, args.distribution)
    out = {}
    for i, (name, _) in enumerate(flat):
        nums = []
        for v in values:
            row = _flatten(sym.qualified, v)[i][1] if v is not None else None
            nums.append(row.n if isinstance(row, Q) else None)
        out[name] = montecarlo.stats(nums, args.seed, args.distribution, errors)
    return out


def _reportable(v: Q, sources) -> bool:
    """Print the per-method tolerance report under this value?"""
    from .evaluator import hidden_spread

    return _is_derived_tolerance(v, sources) or hidden_spread(v)


def _is_derived_tolerance(v: Q, sources) -> bool:
    """True unless the value simply carries one source tolerance unchanged."""
    if len(v.c) > 1:
        return True
    if not v.c:
        return False
    (label, (lo, hi)), = v.c.items()
    src = sources.get(label)
    if src is None:
        return True
    return not (abs(lo + src.minus) < 1e-15 and abs(hi - src.plus) < 1e-15)


def _flatten(name: str, v):
    """Expand record values into one row per field: link.length, link.mass, ..."""
    if isinstance(v, RecordVal):
        rows = []
        for field, fv in v.fields.items():
            rows.extend(_flatten(f"{name}.{field}", fv))
        return rows
    if isinstance(v, Vec3):
        return [(f"{name}.{axis}  [{v.geo}<{v.frame.name}>]" if axis == "x" else f"{name}.{axis}", c)
                for axis, c in zip("xyz", v.xyz)]
    return [(name, v)]


def cmd_deploy(args) -> int:
    """daponte deploy (spec 11.6, 16.1): build a bundle for a named target; --install and --activate are separate."""
    import json
    import shutil
    from pathlib import Path

    from . import provenance, std_deploy
    from . import typesys as T
    from .evaluator import DependencyFailed, Evaluator

    if _native_eval_wanted(args):
        from . import native
        try:
            got = native.evaluate(Path(args.path), mode="--deploy",
                                  middle=[args.bundle, args.target, str(Path(args.out)) if args.out else "",
                                          str(Path(args.install)) if args.install else "", str(Path(args.path).parent)]
                                  + (["--activate"] if args.activate else []),
                                  name=args.path, log=lambda m: print(m, file=sys.stderr))
        except (native.NativeUnavailable, native.NotCompiled):
            got = None
        if got is not None and got.code != 3:  # 3: a value that fails or a policy not met, said by Python
            sys.stdout.write(got.out)
            sys.stderr.write(got.errors)
            return got.code
    result = check_file(args.path)
    _print_diags(result)
    if not result.ok or result.checker is None:
        return 1
    ck = result.checker
    syms = {s.qualified: s for s in ck.symbols if s.kind == "const"}
    picked = {}
    for flag, kind in ((args.bundle, "DeployBundle"), (args.target, "DeployTarget")):
        s = syms.get(flag)
        if s is None or not (isinstance(s.type, T.OpaqueType) and s.type.kind == kind):
            have = sorted(n for n, x in syms.items() if isinstance(x.type, T.OpaqueType) and x.type.kind == kind)
            print(f"error: '{flag}' is not a {kind} constant here (found: {', '.join(have) or 'none'})", file=sys.stderr)
            return 1
        picked[kind] = s
    ev = Evaluator(ck)
    try:
        bundle, target = ev.const(picked["DeployBundle"]), ev.const(picked["DeployTarget"])
    except DaPonteError as err:
        print(err.diagnostic.render(), file=sys.stderr)
        return 1
    except DependencyFailed as dep:
        d = ev.failed.get(dep.sym)
        print(d.render() if d is not None else f"error: {dep.sym.qualified} failed", file=sys.stderr)
        return 1
    found = std_deploy.problems(bundle, target)
    for code, msg in found:
        print(f"error[{code}]: {msg}", file=sys.stderr)
    if found:
        print(f"deployment refused before activation: {len(found)} mismatch(es); nothing was written", file=sys.stderr)
        return 1
    policies = result.program.entry.package.provenance if result.program and result.program.entry else {}
    policy = policies.get("hardware", provenance.DEFAULT_RELEASE)
    checked = provenance.check_policy(ck, "hardware", policy, [picked["DeployBundle"]])
    for d in checked.violations:
        print(d.render(), file=sys.stderr)
    if checked.violations:
        print("deployment refused: the hardware provenance policy is not met; nothing was written", file=sys.stderr)
        return 1
    manifest = bundle.manifest()
    manifest["id"] = bundle.id
    manifest["target"] = {"name": target.name, "board": target.board}
    manifest["provenance"] = {"policy": "hardware", "waivers_used": checked.waivers_used}
    root = result.program.entry.package.root if result.program and result.program.entry else Path(args.path).parent
    out = Path(args.out) if args.out else root / "build" / "deploy" / bundle.name
    out.mkdir(parents=True, exist_ok=True)
    _write_text(out / "bundle.json", json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    print(f"built bundle {bundle.name} ({bundle.id}) for {target.name}: {out}")
    if args.install is None:
        if args.activate:
            print("error: --activate needs --install DIR (install first, then activate)", file=sys.stderr)
            return 1
        print("  not installed: run again with --install DIR")
        return 0
    dest = Path(args.install)
    installed = dest / "bundles" / bundle.id
    if not installed.exists():
        tmp = dest / "bundles" / (bundle.id + ".tmp")
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(out, tmp)
        tmp.replace(installed)
    print(f"installed {bundle.id} in {installed} (not active)")
    if not args.activate:
        print("  not activated: run again with --activate")
        return 0
    record = {"bundle": bundle.id, "name": bundle.name, "target": target.name}
    _write_text(dest / "active.json", json.dumps(record, indent=2, sort_keys=True) + "\n")
    print(f"activated {bundle.id} on {target.name}: recorded in {dest / 'active.json'}")
    print("  this build has no device transport: nothing was sent to hardware")
    return 0


def cmd_extension(args) -> int:
    """daponte extension list|activate|deactivate (spec 14.4): plugins run only once activated."""
    from pathlib import Path

    from . import extensions
    from .loader import Loader

    if _native_eval_wanted(args):
        from . import native
        try:
            got = native.command(["--extension", args.ext_command, str(extensions.home()), str(Path(args.path).resolve())]
                                 + ([args.name] if args.ext_command != "list" else []), log=lambda m: print(m, file=sys.stderr))
        except (native.NativeUnavailable, native.NotCompiled):
            got = None
        if got is not None and got.code != 3:  # 3: a dependency from git
            sys.stdout.write(got.out)
            sys.stderr.write(got.errors)
            return got.code
    loader = Loader()
    pkg = loader.find_package(Path(args.path).resolve())
    found = {}
    if pkg.extension is not None:
        found[pkg.name] = pkg.extension
    for alias, root in pkg.deps.items():
        if (root / named(root, "daponte.toml")).is_file():
            dep = loader.read_manifest(root)
            if dep.extension is not None:
                found[dep.name] = dep.extension
    for d in loader.diags:
        print(d.render(), file=sys.stderr)
    if args.ext_command == "list":
        if not found:
            print("no extension packages here or among the dependencies")
            return 0
        for name, ext in sorted(found.items()):
            print(f"{name} {ext.version}: {extensions.status(ext)}")
            print(f"  namespaces: {', '.join(f'{name}.{n}' for n in ext.namespaces)} (in @{ext.annotation} modules)"
                  if ext.annotation != "*" else f"  namespaces: {', '.join(ext.namespaces)} (any module)")
            print(f"  effects: {'; '.join(extensions.EFFECTS[e] for e in ext.effects)}")
            print(f"  plugin: {ext.plugin} (sha256 {ext.digest()[:16]}…)")
        return 0
    ext = found.get(args.name)
    if ext is None:
        print(f"error: no extension package named '{args.name}' here or among the dependencies"
              + (f" (found: {', '.join(sorted(found))})" if found else ""), file=sys.stderr)
        return 1
    if args.ext_command == "deactivate":
        print(f"{args.name}: " + ("deactivated" if extensions.deactivate(ext) else "was not active"))
        return 0
    extensions.activate(ext)
    print(f"activated {args.name} {ext.version}: its plugin {ext.plugin.name} (sha256 {ext.digest()[:16]}…) may now "
          f"run when a build imports it")
    print(f"  effects: {'; '.join(extensions.EFFECTS[e] for e in ext.effects)}")
    print("  any change to the plugin file needs activating again")
    return 0


def cmd_teach(args) -> int:
    """daponte teach (spec 11.7): a recorded demonstration becomes a new, reviewable source file."""
    import math
    from pathlib import Path

    from . import teach
    from .diagnostics import Diagnostic, Severity
    from .evaluator import DependencyFailed, Evaluator
    from .std_cad import revision

    if _native_eval_wanted(args):
        from . import native
        into = Path(args.into)
        try:
            got = native.evaluate(Path(args.path), mode="--teach",
                                  middle=[args.robot, str(Path(args.input)), str(Path(args.input).resolve()), str(into),
                                          str(into.parent.resolve()), repr(args.tolerance_deg), repr(args.dwell_s)]
                                  + (["--draft"] if args.draft else []) + (["--cross-revision"] if args.cross_revision else []),
                                  name=None if Path(args.path).is_dir() else str(Path(args.path)),
                                  log=lambda m: print(m, file=sys.stderr))
        except (native.NativeUnavailable, native.NotCompiled):
            got = None
        if got is not None and got.code != 3:  # 3: a package, robot or log the compiler in Da Ponte leaves to Python
            sys.stdout.write(got.out)
            sys.stderr.write(got.errors)
            return got.code
    entry, _, rc = _entry_for(args)
    if entry is None:
        return rc
    result = check_file(entry)
    _print_diags(result)
    if not result.ok or result.checker is None:
        return 1
    sym = next((s for s in result.checker.symbols if s.kind == "const" and s.qualified == args.robot), None)
    if sym is None:
        print(f"error: no constant '{args.robot}' in {entry}", file=sys.stderr)
        return 1
    try:
        robot = Evaluator(result.checker).const(sym)
    except DaPonteError as err:
        print(err.diagnostic.render(), file=sys.stderr)
        return 1
    except DependencyFailed as dep:
        print(f"error: {dep.sym.qualified} failed to evaluate", file=sys.stderr)
        return 1
    if not hasattr(robot, "movable"):
        print(f"error: {args.robot} is not a robot", file=sys.stderr)
        return 1
    into = Path(args.into)
    try:
        text, failures = teach.teach(Path(args.input), robot, args.robot, revision(robot), into,
                                     math.radians(args.tolerance_deg), args.dwell_s, args.draft, args.cross_revision)
    except teach.TeachError as err:
        print(Diagnostic(err.code, Severity.ERROR, str(err), None, notes=err.notes, help=err.help).render(),
              file=sys.stderr)
        return 1
    if failures and not args.draft:
        print(Diagnostic("TEACH_CHECK_FAILED", Severity.ERROR, f"generation stopped: {failures[0]}", None,
                         notes=failures[1:], help="fix the demonstration, or pass --draft to write a labelled draft"
                         ).render(), file=sys.stderr)
        print(f"nothing was written to {into}", file=sys.stderr)
        return 1
    into.parent.mkdir(parents=True, exist_ok=True)
    tmp = into.with_name(into.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    if into.exists():  # created meanwhile: still never overwrite
        tmp.unlink()
        print(f"error: {into} appeared while teaching; nothing was written", file=sys.stderr)
        return 1
    tmp.replace(into)
    print(f"wrote {into}" + (" (DRAFT: checks failed, see its header)" if failures else ""))
    for line in text.splitlines():
        if line.startswith("//   segment") or line.startswith("// Fit") or line.startswith("// Checks"):
            print("  " + line[3:])
    return 0


def cmd_diff(args) -> int:
    """daponte diff (spec 16.7): a model trace against a recording, joint by joint."""
    import math
    from pathlib import Path

    from . import native, runlog, teach
    from .diagnostics import Diagnostic, Severity

    if _native_eval_wanted(args):
        try:
            got = native.command(["--diff", str(Path(args.model)), str(Path(args.recording)), repr(args.tolerance_deg)]
                                 + (["--cross-revision"] if args.cross_revision else []),
                                 log=lambda m: print(m, file=sys.stderr))
        except (native.NativeUnavailable, native.NotCompiled):
            got = None
        if got is not None and got.code != 3:  # 3: a log Python reads (its header is not JSON)
            sys.stdout.write(got.out)
            sys.stderr.write(got.errors)
            return got.code
    try:
        model, rec = runlog.read(Path(args.model)), runlog.read(Path(args.recording))
        tol = math.radians(args.tolerance_deg)
        rows, head = teach.diff(model, rec, tol, args.cross_revision)
    except (runlog.LogError, teach.TeachError) as err:
        print(Diagnostic(err.code, Severity.ERROR, str(err), None, help=getattr(err, "help", None)).render(),
              file=sys.stderr)
        return 1
    print(teach.render_diff(rows, head, tol), end="")
    return 0 if all(r.status == "ok" for r in rows) else 1


def cmd_pcb(args) -> int:
    """daponte pcb refresh: the explicit offline job that makes a board snapshot (spec 10.8.4)."""
    from pathlib import Path

    from .pcb_refresh import kicad_cli, refresh
    from .std_pcb import PcbError, load

    code = _native_command(args, ["--pcb-refresh", str(Path(args.source).resolve()), str(Path(args.out).resolve()),
                                  args.board_id or "", kicad_cli() or ""])
    if code is not None:
        return code
    try:
        path = refresh(Path(args.source), Path(args.out), args.board_id)
    except PcbError as err:
        print(f"error[{err.code}]: {err}", file=sys.stderr)
        print("no new snapshot was published; the previous one (if any) is unchanged", file=sys.stderr)
        return 1
    snap = load(path, pinned=False)
    m = snap.manifest
    print(f"wrote snapshot {snap.board_id} rev {snap.revision} to {path.parent}")
    print(f"  {len(m['mounting'])} mounting holes, {len(m['components'])} components, "
          f"{len(m['cutouts'])} cutout(s), {m['thickness']:g} mm thick")
    for c in m["checks"]:
        print(f"  {c['kind']}: {c['outcome']}" + (f" ({c.get('reason')})" if c.get("reason") else ""))
    for note in m["derivation"]["notes"]:
        print(f"  note: {note}")
    return 0


def cmd_impact(args) -> int:
    from .impact import impact, render, to_json

    if _native_eval_wanted(args) and args.to != "":
        from pathlib import Path

        from . import native
        try:
            got = native.evaluate(Path(args.path), mode="--impact",
                                  middle=[args.name] + (["--to", args.to] if args.to is not None else [])
                                  + (["--json"] if args.format == "json" else []),
                                  name=args.path, log=lambda m: print(m, file=sys.stderr))
        except (native.NativeUnavailable, native.NotCompiled):
            got = None
        if got is not None and got.code != 3:  # 3: a choose the change reaches
            sys.stdout.write(got.out)
            sys.stderr.write(got.errors)
            return got.code
    entry, _, code = _entry_for(args)
    if entry is None:
        return code
    result = check_file(entry)
    if not result.ok:
        _print_diags(result)
        return 1
    try:
        report = impact(result, args.name, args.to, target_only=args.format != "json")
    except DaPonteError as err:
        print(err.diagnostic.render(), file=sys.stderr)
        return 1
    except ValueError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    if args.to is not None and report.after is None and report.after_result is not None:
        print("the proposed value does not check or evaluate:", file=sys.stderr)
        _print_diags(report.after_result.check)
        return 1
    if args.format == "json":
        import json

        print(json.dumps(to_json(report, result.checker), indent=2, ensure_ascii=False))
    else:
        print(render(report, args.to))
    return 0


def _entry_for(args):
    """Which file to check: the file given, or (for a folder, or with --target) the package or target entry.
    Returns (entry path or None, target dict or None, exit code if there is no entry)."""
    from pathlib import Path

    from . import targets as tg

    p = Path(args.path)
    wanted = getattr(args, "target", None)
    if not wanted and not p.is_dir():
        return p, None, 0
    pkg, diags = tg.find_package(p)
    for d in diags:
        print(d.render(), file=sys.stderr)
    if diags.has_errors:
        return None, None, 1
    if wanted:
        if wanted not in pkg.targets:
            known = f"; targets: {', '.join(sorted(pkg.targets))}" if pkg.targets else "; it declares no [targets]"
            print(f"error: {pkg.root / 'daponte.toml'} has no target '{wanted}'{known}", file=sys.stderr)
            return None, None, 1
        target = pkg.targets[wanted]
        return target["entry"], target, 0
    if pkg.entry is None:
        if (Path(pkg.root) / "daponte.toml").exists():
            print("error: this package's daponte.toml declares no entry; give a file", file=sys.stderr)
        else:
            print(f"error: {args.path} has no daponte.toml to name an entry; give a .dp file", file=sys.stderr)
        return None, None, 1
    return pkg.entry, None, 0


def _resolve_target(args, result, ev, target):
    """(symbol, value) for a target's export, after the kind check; prints problems and returns None."""
    from . import targets as tg

    res, problems = tg.resolve_export(result, args.target, target)
    if res is not None and target["kind"] != "firmware":
        value = dict(ev.values).get(res.symbol)
        problems = tg.check_value(res, value, target)
        if not problems:
            return res, value
    elif res is not None:
        return res, None
    for d in problems:
        print(d.render(), file=sys.stderr)
    return None


def _native_command(args, argv: list[str]) -> int | None:
    """The exit code of the compiler written in Da Ponte run with `argv`, after writing what it writes (item 178m);
    None when --python asks for Python, the compiler is not there, or it leaves the command to Python (exit 3)."""
    from . import native

    if not _native_eval_wanted(args):
        return None
    try:
        got = native.command(argv, log=lambda m: print(m, file=sys.stderr))
    except (native.NativeUnavailable, native.NotCompiled):
        return None
    if got.code == 3:
        return None
    sys.stdout.write(got.out)
    sys.stderr.write(got.errors)
    return got.code


def cmd_lock(args) -> int:
    """Write daponte.lock (or with --check, compare the current resolution with it) (spec 12.8)."""
    from pathlib import Path

    from . import deps
    from . import native
    from . import targets as tg

    if _native_eval_wanted(args):
        try:
            got = native.lock(Path(args.path), args.check, log=lambda m: print(m, file=sys.stderr))
        except (native.NativeUnavailable, native.NotCompiled):
            got = None
        if got is not None and got.code != 3:
            sys.stdout.write(got.out)
            sys.stderr.write(got.errors)
            return got.code

    pkg, diags = tg.find_package(Path(args.path))
    if pkg.implicit:
        print("error: no daponte.toml here; a lockfile belongs to a package", file=sys.stderr)
        return 1
    text, problems = deps.lock_text(pkg.root)
    for d in problems:
        print(d.render(), file=sys.stderr)
    if any(d.severity.name == "ERROR" for d in problems):
        return 1
    path = pkg.root / named(pkg.root, deps.LOCK_FILE)
    if args.check:
        if not path.is_file():
            print(f"{path} does not exist; run `daponte lock`", file=sys.stderr)
            return 1
        _, pkgs, _, _ = deps.resolve_all(pkg.root)
        issues = deps.verify(pkg.root, list(pkgs.values()))
        stale = [p for _, p, dev in issues if not dev]
        for _, p, dev in issues:
            print(("note: " if dev else "error: ") + p, file=sys.stdout if dev else sys.stderr)
        if not stale:
            print(f"{path.name} matches the current resolution"
                  + (" (with development path dependencies)" if issues else ""))
        return 1 if stale else 0
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(path)
    n = text.count("[[package]]")
    print(f"wrote {path} ({n} package{'s' if n != 1 else ''})")
    return 0


def cmd_explain(args) -> int:
    """Explain a diagnostic code, a declaration, or a built artifact (spec 16.1)."""
    from pathlib import Path

    from . import explain as ex

    what = args.what
    if ex.CODE.match(what):
        code = _native_command(args, ["--explain-code", what])
        if code is not None:
            return code
        lines = ex.explain_code(what)
        if lines is None:
            print(f"error: {what} is not a Da Ponte diagnostic code", file=sys.stderr)
            return 1
        print("\n".join(lines))
        return 0
    p = Path(what)
    if p.is_file() and p.suffix not in (".dp", ".vey"):
        if _native_eval_wanted(args):  # the compiler written in Da Ponte works out its inputs again (item 178m)
            from . import native
            try:
                got = native.command(["--explain-artifact", str(p.resolve()), str(native.STDLIB), what],
                                     log=lambda m: print(m, file=sys.stderr))
            except (native.NativeUnavailable, native.NotCompiled):
                got = None
            if got is not None and got.code != 3:  # 3: what it leaves to Python
                sys.stdout.write(got.out)
                sys.stderr.write(got.errors)
                return got.code
        lines, ok = ex.explain_artifact(p)
        print("\n".join(lines))
        return 0 if ok else 1
    if _native_eval_wanted(args):
        from . import native
        try:
            got = native.evaluate(Path(args.path), mode="--explain-name", middle=[what], name=str(Path(args.path)),
                                  log=lambda m: print(m, file=sys.stderr))
        except (native.NativeUnavailable, native.NotCompiled):
            got = None
        if got is not None and got.code != 3:  # 3: a recorded choose, or a constant that fails, is left to Python
            sys.stdout.write(got.out)
            sys.stderr.write(got.errors)
            return got.code
    entry, _, rc = _entry_for(argparse.Namespace(path=args.path, target=None))
    if entry is None:
        return rc
    result = check_file(entry)
    _print_diags(result)
    if result.checker is None or not result.ok:
        return 1
    lines, ok = ex.explain_name(result, what)
    print("\n".join(lines))
    return 0 if ok else 1


def cmd_debug(args) -> int:
    """`daponte debug`: served by the compiler written in Da Ponte once it is built (item 178), else by debugger.py."""
    from . import debugger
    from . import native

    if _native_eval_wanted(args):
        try:
            return native.debug(log=lambda m: print(m, file=sys.stderr))
        except (native.NativeUnavailable, native.NotCompiled):
            pass
    return debugger.main()


def cmd_lsp(args) -> int:
    from . import lsp
    from . import native

    if _native_eval_wanted(args):
        try:
            return native.lsp(log=lambda m: print(m, file=sys.stderr))
        except (native.NativeUnavailable, native.NotCompiled):
            pass
    return lsp.serve()


def cmd_inspect(args) -> int:
    from pathlib import Path

    from . import explain as ex

    code = _native_command(args, ["--inspect", str(Path(args.artifact).resolve()), str(Path(args.artifact))])
    if code is not None:
        return code
    lines, ok = ex.inspect_artifact(Path(args.artifact))
    print("\n".join(lines))
    return 0 if ok else 1


def cmd_docs(args) -> int:
    """Write API documentation for a package (spec 17.4)."""
    from pathlib import Path

    from . import __version__, docs, native

    if _native_eval_wanted(args):
        generated = [f"Da Ponte {__version__} (spec revision 1.0)"] + docs._backends()
        try:
            got = native.command(["--docs", str(Path(args.path).resolve()), str(native.STDLIB), str(Path(args.out)) if args.out else "",
                                  args.format, "--name", str(Path(args.path))] + [x for g in generated for x in ("--generated", g)],
                                 log=lambda m: print(m, file=sys.stderr))
        except (native.NativeUnavailable, native.NotCompiled):
            got = None
        if got is not None and got.code != 3:  # 3: something in it is left to Python
            sys.stdout.write(got.out)
            sys.stderr.write(got.errors)
            return got.code
    entry, _, rc = _entry_for(argparse.Namespace(path=args.path, target=None))
    if entry is None:
        return rc
    files = [entry]
    if Path(args.path).is_dir():  # a package: every source file gets a page, imported or not
        from . import targets as tg
        pkg, _ = tg.find_package(Path(args.path))
        files = sorted({entry.resolve(), *(f.resolve() for f in source_files(pkg.source_root))})
    results = []
    for f in files:
        result = check_file(f)
        _print_diags(result)
        if not result.ok or result.checker is None:
            return 1
        results.append(result)
    out = Path(args.out) if args.out else results[0].program.entry.package.root / "build" / "docs"
    out.mkdir(parents=True, exist_ok=True)
    pages = docs.generate(results)
    for name, md in pages.items():
        if args.format == "html":
            path = out / name.replace(".md", ".html")
            text = docs.to_html(md, name[:-3])
        else:
            path, text = out / name, md
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(text, encoding="utf-8", newline="\n")
        tmp.replace(path)
    print(f"wrote {len(pages)} page(s) to {out}")
    return 0


def cmd_import(args) -> int:
    """A part from another CAD program (a STEP file) written as Da Ponte source (roadmap item 191d); a file an earlier
    import wrote is updated instead, the CAD change carried in and the person's edits kept (191f)."""
    from pathlib import Path

    from . import onshape

    web = onshape.is_url(args.step)
    step = Path("part" if web else args.step)
    if not web and not step.is_file():
        print(f"error: {args.step}: no such file", file=sys.stderr)
        return 1
    try:
        from . import cad_sync
    except ImportError:
        print("error: daponte import needs CadQuery (pip install cadquery)", file=sys.stderr)
        return 1
    out = Path(args.out) if args.out else step.with_suffix(".dp")
    rename = direct = None
    if web:  # an Onshape Part Studio: Onshape exports its STEP and lists its feature tree (191g)
        try:
            tree, studio = onshape.studio(args.step, out.parent / ".daponte" / "import" / (out.stem + ".step"))
        except onshape.OnshapeError as err:
            print(f"error: {err}", file=sys.stderr)
            return 1

        def direct(step, module, part):  # Onshape's features written one by one, checked against its STEP (191i)
            from . import onshape_features

            return onshape_features.translate(studio, step, module, part)

        rounds = [f"{n} ({k})" for n, k, _ in tree.features if k in onshape.FILLET_TYPES + onshape.CHAMFER_TYPES]
        print(f"{out.stem}: {len(tree.features)} features in Onshape's tree"
              + (f"; fillets and chamfers: {', '.join(rounds)}" if rounds else ""))

        def rename(src: str) -> str:
            text, done = onshape.named_from_tree(src, tree)
            for old, new in done:
                print(f"  {old} is {new} in Onshape")
            return text

        step = tree.step
    if step.suffix.lower() == ".sldprt":  # a SolidWorks part: SolidWorks writes its STEP and lists its feature tree (191g)
        from . import solidworks

        try:
            tree = solidworks.feature_tree(step.resolve(), out.parent / ".daponte" / "import" / (step.stem + ".step"))
        except solidworks.SolidWorksError as err:
            print(f"error: {err}", file=sys.stderr)
            return 1
        rounds = [f"{n} ({k})" for n, k, _ in tree.features if k in solidworks.FILLET_TYPES + solidworks.CHAMFER_TYPES]
        print(f"{step.name}: {len(tree.features)} features in SolidWorks' tree"
              + (f"; fillets and chamfers: {', '.join(rounds)}" if rounds else ""))

        def rename(src: str) -> str:
            text, done = solidworks.named_from_tree(src, tree)
            for old, new in done:
                print(f"  {old} is {new} in SolidWorks")
            return text

        step = tree.step
    from . import cad_assembly

    try:
        r = cad_assembly.convert_assembly(step, out, budget=args.time, force=args.force, cnc=args.cnc)
        print(r.said)
        return 0
    except cad_assembly.NotAssembly:
        pass  # one part: the part converter below
    except (FileExistsError, RuntimeError, ValueError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    rc, said = cad_sync.imported(step, out, module=args.module, part=args.part, force=args.force, budget=args.time,
                                 rename=rename, direct=direct)
    print(said, file=sys.stderr if rc else sys.stdout)
    if rc == 0 and args.cnc:
        import re

        from .cad_connect import write_cnc
        from .cad_import import _solid

        text = out.read_text(encoding="utf-8")
        module = re.search(r"(?m)^module (\w+)", text).group(1)
        part = re.findall(r"(?m)^ +export const (\w+) =", text)[-1]
        f, new = write_cnc(out, module, part, _solid(step))
        print(f"{'wrote' if new else 'kept your'} {f}: a milling job for {part} (daponte build it for G-code)")
    return rc


def cmd_sync(args) -> int:
    """A STEP file and the Da Ponte source made from it kept one design, both ways, while either is edited (191f)."""
    import time
    from pathlib import Path

    step = Path(args.step)
    out = Path(args.out) if args.out else step.with_suffix(".dp")
    try:
        from . import cad_sync
    except ImportError:
        print("error: daponte sync needs CadQuery (pip install cadquery)", file=sys.stderr)
        return 1
    if not (step.is_file() or out.is_file()):
        print(f"error: neither {step} nor {out} exists", file=sys.stderr)
        return 1
    if not args.once:
        print(f"keeping {step.name} and {out.name} one design (Ctrl+C to stop)")
    while True:
        rc, said = cad_sync.synced(step, out, args.time)
        if said:
            print(said, file=sys.stderr if rc else sys.stdout, flush=True)
        if args.once:
            return rc
        try:
            time.sleep(1.0)
        except KeyboardInterrupt:
            return 0


def cmd_pull(args) -> int:
    """Dimensions changed in SolidWorks (its global variables) written back into the .dp file it was built from."""
    import tempfile
    from pathlib import Path

    doc = Path(args.doc)
    if not doc.is_file():
        print(f"error: {args.doc}: no such file", file=sys.stderr)
        return 1
    source = str(Path(args.source).resolve()) if args.source else "-"
    if _native_eval_wanted(args):
        from . import native

        with tempfile.TemporaryDirectory() as work:
            try:
                got = native.command(["--pull", str(doc.resolve()), source, "--runtime",
                                      str(Path(__file__).resolve().parent / "runtime"), "--work", work])
            except (native.NativeUnavailable, native.NotCompiled):
                got = None
        if got is not None:
            sys.stdout.write(got.out)
            sys.stderr.write(got.errors)
            return got.code
    return pull_into(doc.resolve(), None if source == "-" else Path(source))


def pull_into(doc, source) -> int:
    """`daponte pull` in Python (what the compiler written in Da Ponte does with --pull)."""
    from pathlib import Path

    from . import pull, solidworks

    try:
        got = solidworks.read(doc)
    except solidworks.SolidWorksError as err:
        print(f"error: SolidWorks: {err}", file=sys.stderr)
        return 1
    src = source if source is not None else (Path(got.source) if got.source else None)
    if src is None:
        print(f'error: {doc} has no "Da Ponte source" property: give the .dp file with --source', file=sys.stderr)
        return 1
    try:
        with open(src, encoding="utf-8", newline="") as f:
            raw = f.read()
    except OSError:
        print(f"error: {src} cannot be read", file=sys.stderr)
        return 1
    crlf = "\r\n" in raw
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    dims = pull.dimensions(text, str(src))
    names = {pull.lower_ascii(d.name) for d in dims}
    if not any(pull.quoted_name(e) in names or pull.quoted_name(e) in {n + "_" for n in names} for e in got.equations):
        print(f"error: no global variable in {doc} matches a dimension of {src}: build it with --format solidworks first",
              file=sys.stderr)
        return 1
    r = pull.pulled(text, dims, got.equations, got.length_unit)
    if r.changed:
        out = r.text.replace("\n", "\r\n") if crlf else r.text
        with open(src, "w", encoding="utf-8", newline="") as f:
            f.write(out)
        print(f"pulled {len(r.changed)} value(s) from {doc} into {src}")
    else:
        print(f"{src} already has the values in {doc}")
    for c in r.changed:
        print("  " + c)
    for s in r.skipped:
        print("  not taken: " + s)
    return 0


def cmd_fmt(args) -> int:
    """Rewrite files in the canonical layout, or with --check, list the ones that would change."""
    from pathlib import Path

    from .diagnostics import DaPonteError
    from .fmt import format_source

    files: list[Path] = []
    for p in map(Path, args.paths):
        files += sorted(source_files(p)) if p.is_dir() else [p]
    changed = 0
    for f in files:
        text = f.read_text(encoding="utf-8")
        new = _native_fmt(f) if _native_eval_wanted(args) else None
        if new is False:
            return 1
        try:
            new = format_source(text, str(f)) if new is None else new
        except DaPonteError as err:
            print(err.diagnostic.render(), file=sys.stderr)
            return 1
        if new == text:
            continue
        changed += 1
        if args.check:
            print(f"would reformat {f}")
        else:
            tmp = f.with_name(f.name + ".tmp")
            tmp.write_text(new, encoding="utf-8", newline="\n")
            tmp.replace(f)
            print(f"formatted {f}")
    total = len(files)
    if args.check:
        print(f"{changed} of {total} file(s) would be reformatted" if changed else f"{total} file(s) already formatted")
        return 1 if changed else 0
    print(f"{changed} of {total} file(s) reformatted")
    return 0


def _native_fmt(path):
    """A file laid out by the formatter written in Da Ponte; False when it does not parse (its syntax error written on
    stderr); None to leave it to Python (the native compiler is not available here)."""
    import tempfile

    from . import native

    with tempfile.TemporaryDirectory() as work:
        out = Path(work) / "laid_out.dp"
        try:
            got = native.fmt(path, str(path), out, log=lambda m: print(m, file=sys.stderr))
        except (native.NativeUnavailable, native.NotCompiled):
            return None
        if got.code != 0:
            print(got.errors.rstrip("\n"), file=sys.stderr)
            return False
        return out.read_text(encoding="utf-8")


def cmd_test(args) -> int:
    """Run the @test modules of a file, or of every source and tests/ file in a package (spec 9.5)."""
    from pathlib import Path

    from . import testing
    from . import targets as tg

    p = Path(args.path)
    if p.is_dir():
        pkg, diags = tg.find_package(p)
        roots = [pkg.source_root, pkg.root / "tests"]
        files = sorted({f for r in roots if r.is_dir() for f in source_files(r)})
    else:
        files = [p]
    counts = {"pass": 0, "fail": 0, "unknown": 0}
    broken = 0
    empty = []  # files whose @test modules declare constants but hold no test
    for f in files:
        native_got = _native_tests(f) if _native_eval_wanted(args) else None
        if native_got == "broken":  # the native checker wrote its diagnostics
            broken += 1
            continue
        result = check_file(f) if native_got is None else None
        if result is not None and not result.ok:
            _print_diags(result)
            broken += 1
            continue
        if native_got is not None:
            outcomes, skipped, has_consts = native_got
        else:
            outcomes, skipped, has_consts = testing.run(result), testing.not_tests(result), \
                testing.has_test_constants(result)
        if skipped:
            print(testing.not_tests_note(skipped))
        for o in outcomes:
            counts[o.status] += 1
            if args.verbose or o.status != "pass":
                print(testing.shown(o))
        if not outcomes and has_consts:
            empty.append(str(f))
    total = sum(counts.values())
    no_tests = total == 0 and bool(empty)  # a check that is not counted must not read as a pass
    if no_tests:
        print("error: " + testing.NO_TESTS.format(files=", ".join(empty)))
    summary = f"{total} test{'s' if total != 1 else ''}: {counts['pass']} passed, {counts['fail']} failed, " \
              f"{counts['unknown']} unknown"
    if broken:
        summary += f"; {broken} file{'s' if broken != 1 else ''} did not check"
    print(summary)
    if counts["unknown"] and not counts["fail"]:
        print("unknown is not a pass: those checks could not be decided either way")
    return 0 if not counts["fail"] and not counts["unknown"] and not broken and not no_tests else 1


def _native_tests(path):
    """The outcomes of a file's tests from the evaluator written in Da Ponte, the exported constants that are not tests
    and whether its @test modules declare constants; "broken" when the file does not check (its
    diagnostics written on stderr); or None to leave them to Python (the native compiler is not available here, or
    the file uses something it does not work out yet)."""
    from . import native
    from .testing import Outcome

    try:
        got = native.tests(Path(path), log=lambda m: print(m, file=sys.stderr), name=str(path))
    except (native.NativeUnavailable, native.NotCompiled):
        return None
    if got.code == 5:
        sys.stderr.write(got.errors)
        return "broken"
    if got.code != 0:
        return None
    out, skipped, has_consts, lines = [], [], False, got.out.split("\n")
    k = 0
    while k < len(lines):
        if lines[k].startswith("@@test "):
            _, status, name = lines[k].split(" ", 2)
            end = lines.index("@@end", k + 1)
            out.append(Outcome(name, status, "\n".join(lines[k + 1:end])))
            k = end
        elif lines[k].startswith("@@skip "):
            _, name, type_name = lines[k].split(" ", 2)
            skipped.append((name, type_name))
        elif lines[k] == "@@consts":
            has_consts = True
        k += 1
    return out, skipped, has_consts


def cmd_init(args) -> int:
    from pathlib import Path

    from . import package

    dest = Path(args.dir) if args.dir else Path(args.name)
    code = _native_command(args, ["--init", str(dest.resolve()), str(dest), args.name] + (["--library"] if args.library else []))
    if code is not None:
        return code
    ok, msg = package.init(dest, args.name, args.library)
    print(msg, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


def cmd_package(args) -> int:
    from pathlib import Path

    from . import native, package
    from . import targets as tg

    if _native_eval_wanted(args):
        try:
            got = native.evaluate(Path(args.path), mode="--package", middle=["--pack"] if args.action == "pack" else [],
                                  log=lambda m: print(m, file=sys.stderr))
        except (native.NativeUnavailable, native.NotCompiled):
            got = None
        if got is not None and got.code != 3:
            sys.stdout.write(got.out)
            sys.stderr.write(got.errors)
            return got.code
    pkg, diags = tg.find_package(Path(args.path))
    if pkg.implicit:
        print("error: no daponte.toml here; run `daponte init` to make a package", file=sys.stderr)
        return 1
    problems, info = package.check(pkg.root)
    for d in problems:
        print(d.render(), file=sys.stderr)
        print(file=sys.stderr)
    errors = [d for d in problems if d.severity.name == "ERROR"]
    warnings = len(problems) - len(errors)
    if errors:
        print(f"package check failed: {len(errors)} error(s), {warnings} warning(s)", file=sys.stderr)
        if args.action == "pack":
            print("nothing was packed", file=sys.stderr)
        return 1
    print(f"package check passed ({pkg.kind} {pkg.name} {pkg.version}): {', '.join(info)}"
          + (f"; {warnings} warning(s)" if warnings else ""))
    if args.action == "pack":
        path, digest = package.pack(pkg.root)
        print(f"wrote {path}\n  sha256 {digest}\n  (a local archive: nothing was published)")
    return 0


def cmd_targets(args) -> int:
    """List the build targets a package declares."""
    from pathlib import Path

    from . import targets as tg

    code = _native_command(args, ["--targets", str(Path(args.path).resolve())])
    if code is not None:
        return code
    pkg, diags = tg.find_package(Path(args.path))
    for d in diags:
        print(d.render(), file=sys.stderr)
    if not pkg.targets:
        print("this package declares no [targets]")
        return 1 if diags.has_errors else 0
    width = max(len(n) for n in pkg.targets)
    for name, t in sorted(pkg.targets.items()):
        entry = t["entry"].relative_to(pkg.root) if pkg.root in t["entry"].parents else t["entry"]
        policy = f", provenance: {t['provenance']}" if t["provenance"] else ""
        print(f"{name:<{width}}  {t['kind']:<13} {t['export']}  (entry {entry.as_posix()}{policy})")
    return 1 if diags.has_errors else 0


def run_program(path: str, program_args: list[str], python: bool = False) -> int:
    """`daponte run prog.dp a b`: check the file, then call its `export fn main(args: Array<Text>) -> Int` with
    ["a", "b"], with file and console input and output allowed; the exit code is what main returns (item 178c).
    The program is built by the native compiler and run (item 178m; built once per version of its sources), unless
    --python or DAPONTE_RUN=python asks for the Python evaluator, or the native compiler cannot build it."""
    import os

    from . import typesys as T
    from .diagnostics import DaPonteError
    from .evaluator import DependencyFailed, Evaluator, Q

    if not python and os.environ.get("DAPONTE_RUN", "") != "python":
        ready = _native_prepared(path)
        if ready is not None and ready.code == 5:  # it does not check, or has no main: said as Python says it
            sys.stderr.write(ready.errors)
            return 1
        if ready is not None and ready.code == 0:
            files = [line[len("@@unit "):] for line in ready.out.splitlines() if line.startswith("@@unit ")]
            exe = _native_program(path, files)
            if exe is not None:
                import subprocess

                sys.stderr.write(ready.errors)  # its warnings
                sys.stdout.flush()
                return subprocess.run([str(exe)] + list(program_args)).returncode
    result = check_file(path)
    _print_diags(result)
    if not result.ok:
        return 1
    root = result.checker.root
    sym = root.members.get("main") if root is not None else None
    ok_sig = (sym is not None and sym.kind == "fn" and sym.exported
              and [type(t) for _, t, _ in sym.params] == [T.ArrayType]
              and isinstance(sym.params[0][1].elem, T.TextType) and T.is_int(sym.ret))
    if not ok_sig:
        span = sym.node.span if sym is not None else result.module.span
        result.diags.error("PROGRAM_NO_MAIN", "a program starts at `export fn main(args: Array<Text>) -> Int` in "
                           "the file's top module, and there is none", span,
                           help="add one, or give --target to evaluate a target instead")
        _print_diags(result)
        return 1
    ev = Evaluator(result.checker)
    ev.io_allowed = True
    from . import std_io

    std_io.PROGRAM_FOLDER = str(Path(path).resolve().parent)
    limits = result.checker.limits
    limits.setdefault("loop_steps", 10 ** 9)  # a program runs as long as it needs; a design's budget stays
    limits.setdefault("call_depth", 2000)
    sys.setrecursionlimit(max(sys.getrecursionlimit(), 20000))
    try:
        code = ev._invoke(sym, {sym.params[0][0]: list(program_args)}, sym.node)
    except DaPonteError as err:
        result.diags.items.append(err.diagnostic)
        _print_diags(result)
        return 1
    except DependencyFailed:
        for d in ev.failed.values():
            if d is not None:
                result.diags.items.append(d)
        _print_diags(result)
        return 1
    assert isinstance(code, Q)
    return int(code.n) & 0xFF if int(code.n) >= 0 else 1


def _native_prepared(path: str):
    """The program checked by the checker written in Da Ponte (native.prepare), or None when the native compiler
    cannot be built here."""
    from . import native

    try:
        return native.prepare(Path(path), path, log=lambda m: print(m, file=sys.stderr))
    except (native.NativeUnavailable, native.NotCompiled):
        return None


def _native_program(path: str, files: list):
    """The program built by the native compiler, kept in the Da Ponte home under a hash of the compiler, of the program's
    file and of every file it loads; None when it cannot be built here (it then runs in the Python evaluator)."""
    import hashlib

    from . import native

    h = hashlib.sha256(native.key().encode())
    for name in sorted([path] + list(files)):
        text = Path(name).read_text(encoding="utf-8") if Path(name).is_file() else ""
        h.update(str(name).encode() + b"\0" + text.encode("utf-8") + b"\0")
    out = native.home() / "programs" / h.hexdigest()[:16]
    stem = Path(path).stem
    exe = out / (stem + (".exe" if sys.platform == "win32" else ""))
    if exe.is_file():
        return exe
    try:
        return native.build(Path(path), out, stem, log=lambda m: print(m, file=sys.stderr))
    except (native.NativeUnavailable, native.NotCompiled):
        return None


def cmd_run(args) -> int:
    """Run a program's main, or evaluate one target's export and report it (spec 12.3)."""
    from . import provenance

    if not args.target:
        extra = [a for a in (args.program_args or []) if a != "--"] if (args.program_args or [""])[0] == "--" \
            else list(args.program_args or [])
        return run_program(args.path, extra, python=getattr(args, "python", False))

    if _native_eval_wanted(args) and not getattr(args, "view", False):
        from . import native
        try:
            got = native.evaluate(Path(args.path), mode="--run-target", middle=[args.target],
                                  log=lambda m: print(m, file=sys.stderr))
        except (native.NativeUnavailable, native.NotCompiled):
            got = None
        if got is not None and got.code != 3:  # 3: a manifest, value or kind the compiler in Da Ponte leaves to Python
            sys.stdout.write(got.out)
            sys.stderr.write(got.errors)
            return got.code
    entry, target, rc = _entry_for(args)
    if entry is None:
        return rc
    if target["kind"] == "firmware":
        print(f"error: firmware targets are built, not run: daponte build --target {args.target}", file=sys.stderr)
        return 1
    result = check_file(entry)
    ev = evaluate(result)
    _print_diags(result)
    if not ev.ok:
        return 1
    found = _resolve_target(args, result, ev, target)
    if found is None:
        return 1
    res, value = found
    print(f"{args.target} ({target['kind']}): {res.symbol.qualified} = {fmt_value(value)}")
    data = provenance.summary(provenance.sources_of(result.checker, res.symbol))
    if data:
        print(f"  data: {data}")
    if getattr(args, "view", False):
        return _view_in_mujoco(value, res.symbol, Path(entry).parent.parent / "build")
    return 0


def cmd_ros_msg(args) -> int:
    """ROS 2 .msg files as a Da Ponte module of records (roadmap item 174)."""
    from . import ros_msg

    if _native_eval_wanted(args):
        from . import native
        try:
            got = native.command(["--ros-msg", str(Path(args.out)), args.out, args.module] + [str(Path(f)) for f in args.files],
                                 log=lambda m: print(m, file=sys.stderr))
        except (native.NativeUnavailable, native.NotCompiled):
            got = None
        if got is not None and got.code != 3:
            sys.stdout.write(got.out)
            sys.stderr.write(got.errors)
            return got.code
    try:
        text = ros_msg.convert([Path(f) for f in args.files], args.module)
    except ros_msg.MsgError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    except OSError as err:
        print(f"error: {err.filename}: {err.strerror}", file=sys.stderr)
        return 1
    try:
        Path(args.out).write_text(text, encoding="utf-8", newline="\n")
    except OSError as err:
        print(f"error: {Path(args.out)}: {err.strerror}", file=sys.stderr)
        return 1
    print(f"wrote {args.out}: {text.count('export record')} records")
    return 0


def _view_in_mujoco(value, sym, out: Path) -> int:
    """Write the robot's MuJoCo model and open it in MuJoCo's own viewer, where its joints can be dragged and the
    simulation run (roadmap item 175). DAPONTE_NO_GUI=1 writes the model and prints the command instead."""
    import os
    import subprocess

    from . import std_mechanics, std_sim

    if isinstance(value, std_mechanics.RobotVal):
        text = std_sim.mjcf(value)
    elif type(value).__name__ == "TreeVal":
        from . import std_kinematics

        text = std_kinematics.mjcf(value)
    else:
        print(f"error: --view shows a robot (mech.chain, a kinematic tree) in MuJoCo; {sym.qualified} is not one",
              file=sys.stderr)
        return 1
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{sym.qualified.replace('.', '_')}.xml"
    _write_text(path, text)
    cmd = [sys.executable, "-m", "mujoco.viewer", f"--mjcf={path}"]
    print(f"  wrote {path}")
    if os.environ.get("DAPONTE_NO_GUI"):
        print("  view with: " + " ".join(cmd))
        return 0
    try:
        import mujoco  # noqa: F401
    except ImportError:
        print("  MuJoCo is not installed (pip install mujoco); the model is written for any MuJoCo viewer")
        return 0
    subprocess.Popen(cmd)
    print("  opened in MuJoCo's viewer: drag a joint's slider, or press space to run the simulation")
    return 0


def _write_text(path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(path)


def _plain_formats(formats) -> tuple:
    """The formats Da Ponte writes itself: a SolidWorks request needs the STEP that SolidWorks imports."""
    plain = tuple(f for f in formats if f != "solidworks")
    return plain + ("step",) if "solidworks" in formats and "step" not in plain else plain


def _solidworks(stem, formats, value=None, source=None) -> list:
    """Native SolidWorks files from the STEP, by SolidWorks itself, in <stem>_solidworks/; `source` is the file the
    value is declared in, whose dimensions become the document's global variables (pull.py)."""
    if "solidworks" not in formats:
        return []
    from pathlib import Path

    from . import solidworks

    if not solidworks.available():
        print("  SolidWorks is not installed here: the STEP is written; open it in SolidWorks yourself")
        return []
    try:
        rep = solidworks.convert(Path(str(stem) + ".step").resolve(), Path(str(stem) + "_solidworks").resolve(),
                                 value, source)
    except solidworks.SolidWorksError as err:
        print(f"  SolidWorks: {err}")
        return []
    for line in rep.lines():
        print("  " + line)
    print(f"  wrote {Path(str(stem) + '_solidworks')} (native .SLDASM / .SLDPRT, saved by SolidWorks)")
    return list(rep.written)


def _solidworks_drawing(out, name: str, sheets: list) -> list:
    """A drawing as a native SolidWorks .SLDDRW, made by SolidWorks itself from the sheets (item 177e)."""
    from pathlib import Path

    from . import solidworks

    if not solidworks.available():
        print("  SolidWorks is not installed here: the PDF and DXF are written; open the DXF in SolidWorks yourself")
        return []
    target = Path(out).resolve() / f"{name}.SLDDRW"
    dxf = target.with_name(f"{name}.sheets.dxf")
    try:
        rep = solidworks.drawing(sheets, dxf, target)
    except solidworks.SolidWorksError as err:
        print(f"  SolidWorks: {err}")
        return []
    finally:
        dxf.unlink(missing_ok=True)
    for line in rep.lines():
        print("  " + line)
    print(f"  wrote {target} (a native drawing, saved by SolidWorks)")
    return list(rep.written)


def _declared_in(sym):
    """The file a value is declared in (its whole path), or None."""
    from pathlib import Path

    name = getattr(getattr(getattr(sym.node, "span", None), "source", None), "name", None)
    return Path(name).resolve() if name and Path(name).is_file() else None


def _write_artifact(kind: str, sym, value, out, formats, ev=None) -> list:
    """Write one artifact's files and report it. Returns the files written."""
    from . import std_cad, std_sim

    stem = out / sym.qualified.replace(".", "_")
    from . import std_assembly, std_laser, std_print3d

    from . import std_visualize

    if kind == "extension":
        from . import extensions
        from .diagnostics import Diagnostic, Severity, DaPonteError

        found = extensions.daponte_backend(sym.type)
        tname = sym.type.decl.qualified if found is not None else sym.type.kind
        try:
            if found is not None:
                written = extensions.lower_daponte(ev, found, value, stem)
            else:
                written = extensions.lower(tname, value, stem)
        except extensions.ExtensionError as err:
            raise DaPonteError(Diagnostic(err.code, Severity.ERROR, f"{sym.qualified}: {err}", None,
                                        help=err.help)) from None
        print(f"{sym.qualified}: {tname} via extension backend "
              + (f"{found[0].package}.{found[1]}" if found is not None
                 else extensions.BACKENDS[tname].backend.describe()['name']))
        for w in written:
            print(f"  wrote {w}")
        return written
    if kind == "drawing":
        from . import std_drawing, system_diagram
        from .diagnostics import Diagnostic, Severity, DaPonteError

        path = out / f"{value.name}.svg"
        if isinstance(value, system_diagram.SystemDiagram):
            _write_text(path, system_diagram.svg(value))
            print(f"{sym.qualified}: {value.daponte_fmt()}")
            for line in value.checks:
                print(f"  checked: {line}")
            print(f"  wrote {path}")
            return [path]
        if isinstance(value, (std_drawing.BlueprintVal, std_drawing.DrawingSetVal, std_drawing.AssemblyDrawingVal)):
            from . import blueprint

            try:
                if isinstance(value, std_drawing.DrawingSetVal):
                    pages = value.pages()
                elif isinstance(value, std_drawing.AssemblyDrawingVal):
                    pages = value.pages()
                else:
                    pages = [value.sheet()]
            except std_drawing.DrawingError as err:
                raise DaPonteError(Diagnostic(err.code, Severity.ERROR, f"{sym.qualified}: {err}", None)) from None
            written = []
            if isinstance(value, std_drawing.BlueprintVal):
                _write_text(path, pages[0].svg(value.style))
                written.append(path)
                dxf = path.with_suffix(".dxf")  # for any CAD program
                pages[0].dxf(dxf)
                written.append(dxf)
                print(f"{sym.qualified}: {value.bp.report()}")
            elif isinstance(value, std_drawing.AssemblyDrawingVal):
                for k, page in enumerate(pages):
                    one = out / f"{value.name}_{k + 1}.svg"
                    _write_text(one, page.svg(value.style))
                    page.dxf(one.with_suffix(".dxf"))
                    written += [one, one.with_suffix(".dxf")]
                print(f"{sym.qualified}: {value.ad.report()}")
            else:
                print(f"{sym.qualified}: {value.report()}")
            pdf = out / f"{value.name}.pdf"
            blueprint.write_pdf(pdf, pages, value.styles if isinstance(value, std_drawing.DrawingSetVal)
                                else value.style)
            written.append(pdf)
            for w in written:
                print(f"  wrote {w}")
            if "solidworks" in formats:
                names = (value.page_names() if not isinstance(value, std_drawing.BlueprintVal) else [value.name])
                written += _solidworks_drawing(out, value.name, list(zip(blueprint.sheet_names(names), pages)))
            return written
        try:
            _write_text(path, std_drawing.svg(value))
        except std_drawing.DrawingError as err:
            raise DaPonteError(Diagnostic(err.code, Severity.ERROR, f"{sym.qualified}: {err}", None)) from None
        print(f"{sym.qualified}: {value.daponte_fmt()}, scale {value.scale_text} on {value.layout()['sheet']}")
        print(f"  wrote {path}")
        return [path]
    if kind == "schematic":
        from . import std_schematic

        written = std_schematic.build(value, out / value.name)
        print(f"{sym.qualified}: {value.daponte_fmt()}")
        print(f"  wrote {out / value.name} (KiCad read it back: the netlist is exactly the declared nets)")
        return written
    if kind == "pcb":
        from . import std_board

        written = std_board.build(value, out / value.name)
        print(f"{sym.qualified}: {value.daponte_fmt()}")
        print(f"  wrote {out / value.name} ({len(written)} files)")
        if not any(w.suffix == ".zip" for w in written):
            print("  KiCad (kicad-cli) was not found, so no Gerber or drill files: open the .kicad_pcb in KiCad, "
                  "or install it and build again")
        else:
            print(f"  for the fab house: {out / value.name / (value.name + '-gerbers.zip')}")
        return written
    if kind == "bom":
        written = [stem.with_name(stem.name + ".csv"), stem.with_name(stem.name + ".md")]
        _write_text(written[0], value.csv())
        _write_text(written[1], value.markdown())
        print(f"{sym.qualified}: {value.report()}")
        for w in written:
            print(f"  wrote {w}")
        return written
    if kind == "platformio":
        from . import firmware

        root = out / value.name
        from . import body_firmware

        if isinstance(value, firmware.ArmFirmware):
            files = firmware.arm_project(value, value.ck)
        elif isinstance(value, body_firmware.BodyFirmware):
            files = body_firmware.body_project(value, value.ck)
        elif type(value).__name__ == "FlightFirmware":
            from . import flight_fw

            files = flight_fw.flight_project(value, value.ck)
        elif type(value).__name__ == "EngineFirmware":
            from . import engine_fw

            files = engine_fw.engine_project(value, value.ck)
        else:
            files = firmware.glove_project(value)
        written = []
        for rel, text in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            _write_text(path, text)
            written.append(path)
        print(f"{sym.qualified}: {value.daponte_fmt()}")
        print(f"  wrote {root} ({len(written)} files; build and flash with `pio run -d {root} -t upload`)")
        return written
    if kind == "ftc" and type(value).__name__ == "ConstantsVal":  # an FRC robot's Constants.java
        path = out / f"{value.name}.java"
        _write_text(path, value.java())
        print(f"{sym.qualified}: {value.daponte_fmt()}")
        print(f"  wrote {path}")
        return [path]
    if kind == "ftc":
        path = out / f"{value.class_name}.java"
        _write_text(path, value.java())
        print(f"{sym.qualified}: {value.report()}")
        print(f"  wrote {path}")
        return [path]
    if kind == "ros":
        from . import ros2

        root = out / value.name
        written = []
        for rel, text in ros2.files(value.mech, value.name, value.rate).items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            _write_text(path, text)
            written.append(path)
        print(f"{sym.qualified}: {value.report()}")
        print(f"  wrote {root} ({len(written)} files)")
        return written
    if kind == "visualization" and hasattr(value, "density"):  # a topology concept (std.fea)
        written = [stem.with_name(stem.name + ".svg")]
        _write_text(written[0], value.svg())
        print(f"{sym.qualified}: {value.report()}")
        for w in written:
            print(f"  wrote {w}")
        return written
    if kind == "visualization":
        written = [stem.with_name(stem.name + ".svg")]
        _write_text(written[0], std_visualize.svg(value))
        print(f"{sym.qualified}: plot '{value.title}', {len(value.series)} series")
    elif kind == "cad" and isinstance(value, std_cad.ViewVal):
        import json

        written = [Path(w) for w in std_cad.export(std_cad.PartVal(value.shape), stem, ("stl",))]
        info = {"view": value.view, "revision": value.rev, "source_revision": value.source_rev,
                "approximation": value.approximation,
                "error_bound_mm": value.error_bound.n * 1000 if value.error_bound is not None else None}
        side = stem.with_name(stem.name + ".view.json")
        _write_text(side, json.dumps(info, indent=2) + "\n")
        written.append(side)
        print(f"{sym.qualified}: {value.view} view of part rev {value.source_rev} ({value.approximation})")
    elif kind == "cad" and isinstance(value, std_assembly.AssemblyVal):
        x, y, z = std_assembly.bbox_mm(value)
        written = [Path(w) for w in std_assembly.export(value, stem, _plain_formats(formats))]
        print(f"{sym.qualified}: assembly of {len(value.instances)} instances "
              f"({', '.join(i.id for i in value.instances)}), {x:.4g} × {y:.4g} × {z:.4g} mm")
        written += _solidworks(stem, formats, value, _declared_in(sym))
    elif kind == "cad":
        x, y, z = value.bbox_mm()
        written = [Path(w) for w in std_cad.export(value, stem, _plain_formats(formats), title=sym.qualified)]
        print(f"{sym.qualified}: {x:.4g} × {y:.4g} × {z:.4g} mm, features: {', '.join(value.features) or 'none'}")
        written += _solidworks(stem, formats, None, _declared_in(sym))
    elif kind == "simulation" and type(value).__name__ == "TreeVal":  # a branching robot (std.kinematics)
        from . import std_kinematics

        from . import sdf

        written = [stem.with_name(stem.name + ".xml"), stem.with_name(stem.name + ".sdf")]
        _write_text(written[0], std_kinematics.mjcf(value))
        _write_text(written[1], sdf.tree(value, sym.qualified.replace(".", "_")))
        print(f"{sym.qualified}: MuJoCo model and SDF of a kinematic tree ({value.report()})")
    elif kind == "simulation" and type(value).__name__ == "WalkVal":  # a walk in MuJoCo (std.kinematics)
        written = [stem.with_name(stem.name + ".walk.csv")]
        _write_text(written[0], value.recording)
        frames = value.recording.count("\n") - 1
        print(f"{sym.qualified}: walk recording, {frames} frames over {value.duration:g} s; {value.report()}")
    elif kind == "simulation" and type(value).__name__ == "RunVal":  # a teleop rehearsal (spec 11.5)
        from . import runlog, std_teleop
        from .std_cad import revision

        written = [stem.with_name(stem.name + ".vlog")]
        header, records = std_teleop.run_log(value, revision(value.mapping.robot))
        runlog.write(written[0], header, records)
        print(f"{sym.qualified}: teleop rehearsal, {value.report()}")
    elif kind == "simulation" and isinstance(value, std_sim.SimRunVal):
        from . import runlog
        from .std_cad import revision

        written = [stem.with_name(stem.name + ".trace.csv"), stem.with_name(stem.name + ".vlog")]
        _write_text(written[0], std_sim.trace_csv(value))
        header, records = std_sim.run_log(value, revision(value.robot) if value.robot is not None else "unknown",
                                          "position servos (sim.run)")
        runlog.write(written[1], header, records)
        print(f"{sym.qualified}: simulation trace, {len(value.trace)} rows over {value.duration:g} s; "
              f"tracking error {value.tracking_error * 1000:.3g} mm; contact: {value.contact}")
    elif kind == "simulation":
        from . import sdf

        written = [stem.with_name(stem.name + ".xml"), stem.with_name(stem.name + ".urdf"),
                   stem.with_name(stem.name + ".sdf")]
        _write_text(written[0], std_sim.mjcf(value))
        _write_text(written[1], std_sim.urdf(value, sym.qualified.replace(".", "_")))
        _write_text(written[2], sdf.chain(value, sym.qualified.replace(".", "_")))
        print(f"{sym.qualified}: MuJoCo model, URDF and SDF, {len(value.joints)} joints ({', '.join(value.names)})")
    elif isinstance(value, std_laser.LaserJobVal):
        written = [stem.with_name(stem.name + ".svg"), stem.with_name(stem.name + ".dxf")]
        _write_text(written[0], std_laser.svg(value))
        _write_text(written[1], std_laser.dxf(value))
        print(f"{sym.qualified}: laser job, {value.report}")
    elif isinstance(value, std_print3d.PrintBuildVal):
        from .std_cad import export as cad_export

        written = [stem.with_name(stem.name + ".3mf"), stem.with_name(stem.name + ".build.md")]
        cad_export(value.part, stem, ["3mf"], title=sym.qualified)
        _write_text(written[1], value.sheet)
        print(f"{sym.qualified}: {value.report}")
    elif isinstance(value, std_print3d.PrintJobVal):
        from .diagnostics import Diagnostic, Severity, DaPonteError
        from .std_mechanics import MechError

        try:
            written, summary = std_print3d.slice_job(value, stem)
        except MechError as err:
            raise DaPonteError(Diagnostic(err.code, Severity.ERROR, f"{sym.qualified}: {err}", None,
                                        help=err.help)) from None
        print(f"{sym.qualified}: print job, {summary}; {value.report}")
    else:  # manufacturing
        from .std_cnc import Program

        written = [stem.with_name(stem.name + suffix) for suffix in (".nc", ".setup.md")]
        made = isinstance(value, Program)
        _write_text(written[0], value.gcode_named(sym.qualified) if made else value.gcode)
        _write_text(written[1], value.sheet_named(sym.qualified) if made else value.sheet)
        print(f"{sym.qualified}: CNC program, {value.count if made else len(value.steps)} steps, "
              f"about {math.ceil(value.minutes)} min")
    for w in written:
        print(f"  wrote {w}")
    return written


def _native_build(args) -> int | None:
    """`daponte build` by the compiler written in Da Ponte: checked, the policy applied, each artifact
    built unless its cache key and files are unchanged, its metadata and the cache written, all as cmd_build does;
    None to leave it to Python (exit 3: a policy that is not met, an artifact that fails or that it does not build
    yet), having kept nothing."""
    from . import buildcache, native

    try:
        got = native.evaluate(Path(args.path), mode="--make",
                              middle=[str(Path(args.out)) if args.out else "", str(Path(args.out).resolve()) if args.out else "",
                                      args.policy or "", args.format or "", buildcache.backend_id("cad")]
                              + (["--clean"] if args.clean else []) + (["--release"] if args.release else [])
                              + (["--target", args.target] if args.target else []),
                              name=str(Path(args.path)), log=lambda m: print(m, file=sys.stderr))
    except (native.NativeUnavailable, native.NotCompiled):
        return None
    if got.code == 3:
        return None
    sys.stdout.write(got.out)
    sys.stderr.write(got.errors)
    return 1 if got.code == 5 else got.code


def _native_artifact(entry, sym, kind: str, out, formats) -> list | None:
    """An artifact built by the evaluator written in Da Ponte (item 178i): its files, after printing what
    _write_artifact prints; None to leave it to Python (a kind it does not build yet, an error, which Python reports
    with its source lines, or no native compiler here)."""
    import os
    import re

    from . import native

    if kind not in ("cad", "bom", "simulation", "manufacturing", "schematic", "ftc", "ros", "platformio", "drawing", "visualization", "pcb",
                    "firmware", "extension") or (kind == "cad" and not all(f in ("stl", "step", "3mf", "solidworks") for f in formats)):
        return None
    try:
        got = native.artifact(Path(entry), sym.qualified, Path(out), formats,
                              log=lambda m: print(m, file=sys.stderr))
    except (native.NativeUnavailable, native.NotCompiled):
        return None
    if got.code != 0:
        return None
    # the evaluator was given the folder resolved; what it says names the folder as it was given here
    given, resolved = str(Path(out)), str(Path(out).resolve())
    files, kept = [], []
    for line in got.out.splitlines():
        if line.startswith("@@wrote "):  # a file in the folder, or in a folder of its own inside it (SolidWorks')
            wrote = Path(line[len("@@wrote "):])
            try:
                files.append(Path(out) / wrote.resolve().relative_to(Path(resolved)))
            except ValueError:
                files.append(Path(out) / wrote.name)
        elif line.startswith("@@kept "):  # a file the build writes but does not list (a project in its folder)
            kept.append(Path(given) / Path(line[len("@@kept "):]).relative_to(resolved))
        else:  # a path it names is written as this system writes it, every separator
            print(re.sub(re.escape(resolved) + r"/[^\s()]*",
                         lambda m: given + os.sep + m.group(0)[len(resolved) + 1:].replace("/", os.sep), line))
    for f in files:
        print(f"  wrote {f}")
    return files + kept


def _write_firmware(name: str, result, module_sym, out) -> list:
    from . import cpp, ir
    from . import targets as tg

    prog = ir.lower(result.checker, tg.module_symbols(result, module_sym))
    header = out / f"{name}.hpp"
    files = [out / "daponte_runtime.hpp", header]
    _write_text(files[0], cpp.RUNTIME)
    _write_text(header, cpp.generate(prog, header.name))
    if prog.messages:  # the words the board's message numbers stand for, for the host to print
        table = out / f"{name}.messages.json"
        _write_text(table, cpp.messages_json(prog))
        files.append(table)
    print(f"{name}: {len(prog.functions)} function(s), {len(prog.constants)} constant(s) compiled"
          + (f"; {len(prog.skipped)} host-only declaration(s) left out" if prog.skipped else ""))
    for f in files:
        print(f"  wrote {f}")
    return files


def cmd_diagram(args) -> int:
    """Draw the robot's system diagrams (every sch.system(...) the package exports) and open them: only those
    values are evaluated, so it is quick even in a project with CAD, simulation and firmware."""
    import os
    import subprocess
    from pathlib import Path

    from . import system_diagram as SD
    from . import typesys as T
    from .diagnostics import DaPonteError
    from .evaluator import Evaluator

    entry, _, rc = _entry_for(args)
    if entry is None:
        return rc
    result = check_file(entry)
    _print_diags(result)
    if not result.ok or result.checker is None:
        return 1
    syms = [s for s in result.checker.symbols if s.kind == "const" and is_public(s) and result.in_package(s)
            and isinstance(s.type, T.OpaqueType) and s.type.kind == "SystemDiagram"]
    if not syms:
        print("no system diagram in this package: add one in an @electrical module, e.g.\n"
              "    import std.schematic as sch;\n"
              "    export const diagram = sch.system(firmware.arm, name: \"arm_system\", remote: firmware.glove,\n"
              "        power: arm_power.arm);", file=sys.stderr)
        return 1
    out = Path(args.out) if args.out else _build_dir(entry)
    out.mkdir(parents=True, exist_ok=True)
    ev = Evaluator(result.checker)
    for sym in syms:
        files = _native_artifact(entry, sym, "drawing", out, ()) if _native_eval_wanted(args) else None
        if files is not None:  # drawn by the evaluator written in Da Ponte, which said what it drew
            for path in files:
                if not args.no_open:
                    print("  opened " + _open_file(path))
            continue
        try:
            d = ev.const(sym)
        except DaPonteError as err:
            print(err.diagnostic.render(), file=sys.stderr)
            return 1
        path = out / f"{d.name}.svg"
        _write_text(path, SD.svg(d))
        print(f"{sym.qualified}: {d.daponte_fmt()}")
        for line in d.checks:
            print(f"  checked: {line}")
        print(f"  wrote {path}")
        if not args.no_open:
            print("  opened " + _open_file(path))
    return 0


def _open_file(path) -> str:
    """Open a file in the system's viewer for it (a browser, for .svg and .html), and say so: a window that opened
    behind this one is not mistaken for nothing happening."""
    import os
    import subprocess

    try:
        if hasattr(os, "startfile"):
            os.startfile(str(path))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])
        return f"in your system's viewer for {path.suffix} files (it may be behind this window)"
    except OSError as err:
        return f"nowhere: {err}; open {path} yourself"


def _build_dir(entry):
    from pathlib import Path

    root = Path(entry).resolve().parent
    while root.parent != root and not (root / named(root, "daponte.toml")).exists():
        root = root.parent
    return (root if (root / named(root, "daponte.toml")).exists() else Path(entry).resolve().parent) / "build"


def cmd_view(args) -> int:
    """Turn a part or assembly in the browser: only that model is evaluated and meshed, into one self-contained
    page (build/<name>.view.html)."""
    from pathlib import Path

    from . import targets as tg
    from . import viewer
    from .diagnostics import DaPonteError
    from .evaluator import Evaluator

    if _native_eval_wanted(args):
        from . import native

        bands = ["--solidworks", str(max(2, args.bands))] if getattr(args, "solidworks", False) else []
        try:  # the compiler written in Da Ponte (item 178m); 3: a model it leaves to Python
            got = native.evaluate(Path(args.path), mode="--view",
                                  middle=[str(Path(args.out)) if args.out else "", args.export or "",
                                          "no" if args.no_open else "open", str(Path(args.path))] + bands,
                                  log=lambda m: print(m, file=sys.stderr))
        except (native.NativeUnavailable, native.NotCompiled):
            got = None
        if got is not None and got.code != 3:
            sys.stdout.write(got.out)
            sys.stderr.write(got.errors)
            return 1 if got.code == 5 else got.code
    entry, _, rc = _entry_for(args)
    if entry is None:
        return rc
    result = check_file(entry)
    _print_diags(result)
    if not result.ok or result.checker is None:
        return 1
    from . import typesys as T

    studies = {"FeaStatic", "FeaThermal", "FeaMap"}
    models = [s for s in result.checker.symbols if s.kind == "const" and is_public(s) and result.in_package(s)
              and (tg.kind_of_type(s.type) == "cad" or (isinstance(s.type, T.OpaqueType) and s.type.kind in studies))]
    if args.export:
        pick = [s for s in models if s.qualified == args.export or s.qualified.endswith("." + args.export)]
        if not pick:
            print(f"error: no part, assembly or FEA study named '{args.export}'; there are: "
                  + ", ".join(s.qualified for s in models), file=sys.stderr)
            return 1
        sym = pick[0]
    elif not models:
        print("error: this package exports no part, assembly or FEA study to view", file=sys.stderr)
        return 1
    else:
        assemblies = [s for s in models if "Assembly" in type(s.type).__name__]
        sym = (assemblies or models)[0]
        others = [s.qualified for s in models if s is not sym]
        if others:
            print(f"viewing {sym.qualified}; also here (pick with --export): {', '.join(others)}")
    if isinstance(sym.type, T.OpaqueType) and sym.type.kind in studies:
        return _view_study(args, entry, result, sym)
    try:
        value = Evaluator(result.checker).const(sym)
        parts = viewer.meshes(value)
    except DaPonteError as err:
        print(err.diagnostic.render(), file=sys.stderr)
        return 1
    except ImportError:
        print("error: viewing a model needs CadQuery (pip install cadquery)", file=sys.stderr)
        return 1
    out = Path(args.out) if args.out else _build_dir(entry)
    out.mkdir(parents=True, exist_ok=True)
    path = out / (sym.qualified.replace(".", "_") + ".view.html")
    what = (f"assembly of {len(parts)} parts" if hasattr(value, "instances") else "part")
    _write_text(path, viewer.html(sym.qualified, what, parts, viewer.joints_of(value, parts)))
    print(f"{sym.qualified}: {what}, {sum(p['triangles'] for p in parts):,} triangles")
    print(f"  wrote {path}")
    if not args.no_open:
        print("  opened " + _open_file(path))
    return 0


def _view_study(args, entry, result, sym) -> int:
    """An FEA study as a heat map on its part: stress, utilisation, displacement or temperature."""
    from pathlib import Path

    from . import fea_view
    from .diagnostics import DaPonteError
    from .evaluator import Evaluator

    try:
        study = Evaluator(result.checker).const(sym)
    except DaPonteError as err:
        print(err.diagnostic.render(), file=sys.stderr)
        return 1
    out = Path(args.out) if args.out else _build_dir(entry)
    out.mkdir(parents=True, exist_ok=True)
    path = out / (sym.qualified.replace(".", "_") + ".fea.html")
    _write_text(path, fea_view.html(sym.qualified, study))
    print(f"{sym.qualified}: {study.report()}")
    print(f"  wrote {path}")
    if getattr(args, "solidworks", False):
        from . import fea_solidworks as FS
        from .solidworks import SolidWorksError

        folder = out / (sym.qualified.replace(".", "_") + "_solidworks")
        try:
            files, legend = FS.write_bands(folder, *FS.entries_of(study), count=max(2, args.bands))
            for line in legend:
                print("  " + line)
            asm = folder / (sym.qualified.replace(".", "_") + ".SLDASM")
            FS.to_solidworks(files, asm, folder / "preview.jpg")
            print(f"  wrote {asm} (a part per band, coloured; the feature tree is the legend)")
            if not args.no_open:
                print("  opened " + _open_file(asm))
        except (SolidWorksError, ValueError) as err:
            print(f"error: {err}", file=sys.stderr)
            return 1
        return 0
    if not args.no_open:
        print("  opened " + _open_file(path))
    return 0


def cmd_build(args) -> int:
    """Build artifacts: every public part, robot and CNC job of the package, or one --target.

    Incremental (spec 7.6, 16.2): an artifact whose cache key (its inputs' content, the compiler,
    backend and settings) and output files are unchanged is neither evaluated nor written again."""
    from pathlib import Path

    from . import buildcache
    from . import targets as tg
    from .diagnostics import DaPonteError
    from .evaluator import DependencyFailed, Evaluator

    if _native_eval_wanted(args):  # the compiler written in Da Ponte builds the package or the target (item 178m)
        code = _native_build(args)
        if code is not None:
            return code
    entry, target, rc = _entry_for(args)
    if entry is None:
        return rc
    result = check_file(entry)
    _print_diags(result)
    if not result.ok or result.checker is None:
        return 1
    ck = result.checker
    firmware_sym = None
    if target is not None:
        res, problems = tg.resolve_export(result, args.target, target)
        problems = problems or (tg.check_static(res, target) if res is not None else [])
        if res is None or problems:
            for d in problems:
                print(d.render(), file=sys.stderr)
            return 1
        if target["kind"] == "firmware":
            firmware_sym, wanted = res.symbol, []
        else:
            wanted = [(res.symbol, target["kind"])]
        policy_name = args.policy or target["provenance"] or ("release" if args.release else None)
        formats_text = args.format or ",".join(target["formats"])
    else:
        # Every public part, robot and CNC job of this package (the entry file and its `self` imports),
        # decided from static types before anything is evaluated. Dependency packages build their own.
        wanted = [(s, tg.kind_of_type(s.type)) for s in ck.symbols
                  if s.kind == "const" and is_public(s) and result.in_package(s) and tg.kind_of_type(s.type)]
        policy_name = args.policy or ("release" if args.release else None)
        formats_text = args.format or "stl,step"
    waivers_used: list = []
    if policy_name is not None:
        from . import provenance

        assert result.program is not None and result.program.entry is not None
        policies = result.program.entry.package.provenance
        if policy_name not in policies and policy_name != "release":
            print(f"error: daponte.toml declares no [provenance.{policy_name}] policy", file=sys.stderr)
            return 1
        policy = policies.get(policy_name, provenance.DEFAULT_RELEASE)
        artifacts = [s for s, _ in wanted]
        if firmware_sym is not None:
            artifacts = [s for s in tg.module_symbols(result, firmware_sym) if s.kind == "const"]
        checked = provenance.check_policy(ck, policy_name, policy, artifacts)
        for d in checked.violations:
            print(d.render(), file=sys.stderr)
            print(file=sys.stderr)
        if checked.violations:
            print(f"{policy_name} build refused: {len(checked.violations)} provenance problem(s); "
                  "nothing was written", file=sys.stderr)
            return 1
        waivers_used = checked.waivers_used
        for w in waivers_used:
            print(f"waiver used ({policy_name}): {w['value']} may be {w['allow']} — {w['reason']}"
                  + (f" (expires {w['expires']})" if w.get("expires") else "")
                  + f"; applies to {', '.join(w['applied_to'])}")
    if not wanted and firmware_sym is None:
        print("nothing to build: the package exports no parts, robots or CNC jobs")
        return 0
    assert result.program is not None and result.program.entry is not None
    out = Path(args.out) if args.out else result.program.entry.package.root / "build"
    if target is not None and not args.out:
        out = out / args.target  # each target builds into its own folder
    out.mkdir(parents=True, exist_ok=True)
    if policy_name is not None:
        # The policy and every waiver used are recorded with the artifacts (spec 7.7).
        record = {"policy": policy_name, "waivers_used": waivers_used}
        _write_text(out / "provenance.json", json.dumps(record, indent=2, sort_keys=True) + "\n")
    formats = tuple(f.strip().lower() for f in formats_text.split(","))
    from .std_cad import FORMATS

    unknown = [f for f in formats if f not in FORMATS]
    if unknown:
        print(f"error: unknown format {', '.join(unknown)}; choose from {', '.join(FORMATS)}", file=sys.stderr)
        return 2
    cache = buildcache.Cache(out, clean=args.clean)
    ev = Evaluator(ck)
    jobs = [(s, k, [s]) for s, k in wanted]
    if firmware_sym is not None:
        jobs.append((firmware_sym, "firmware", [s for s in tg.module_symbols(result, firmware_sym)]))
    rebuilt = 0
    failed: list = []  # an artifact that fails is reported and the rest are still built
    for sym, kind, roots in jobs:
        name = args.target if kind == "firmware" else sym.qualified
        settings = ({"formats": list(formats)} if kind == "cad"
                    else {"solidworks": True} if kind == "drawing" and "solidworks" in formats else {})
        k, inputs = buildcache.key(ck, roots, kind, settings)
        if cache.fresh(name, k):
            print(f"{name}: up to date")
            continue
        why = "; ".join(cache.reasons(name, inputs))
        try:
            # a firmware target is built under its own name: formats carries it ("@firmware:NAME")
            files = (_native_artifact(entry, sym, kind, out, (f"@firmware:{name}",) if kind == "firmware" else formats)
                     if _native_eval_wanted(args) else None)
            if files is not None:
                pass
            elif kind == "firmware":
                files = _write_firmware(name, result, sym, out)
            else:
                files = _write_artifact(kind, sym, ev.const(sym), out, formats, ev)
        except DaPonteError as err:
            print(err.diagnostic.render(), file=sys.stderr)
            failed.append(name)
            continue
        except DependencyFailed as dep:
            d = ev.failed.get(dep.sym)
            print(d.render() if d is not None else f"error: {dep.sym.qualified} failed", file=sys.stderr)
            failed.append(name)
            continue
        except Exception as err:  # a fault in a writer is Da Ponte's: say so, and build the rest
            print(f"error: {name}: internal error while writing it ({type(err).__name__}: {err}); "
                  "this is a bug in Da Ponte", file=sys.stderr)
            failed.append(name)
            continue
        print(f"  rebuilt because: {why}")
        meta_path = out / (name.replace(".", "_") + ".meta.json")
        policy_record = {"name": policy_name, "waivers_used": waivers_used} if policy_name else None
        meta = buildcache.metadata(result, sym, name, kind, k, inputs, files, settings, policy_record)
        _write_text(meta_path, json.dumps(meta, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
        cache.record(name, k, inputs, files + [meta_path], why, str(Path(entry).resolve()))
        rebuilt += 1
    cache.save()
    if failed:
        print(f"{len(failed)} of {len(jobs)} artifact{'s' if len(jobs) != 1 else ''} failed: {', '.join(failed)}; "
              "the others were built", file=sys.stderr)
        return 1
    if rebuilt == 0:
        print("everything is up to date")
    return 0


def cmd_ir(args) -> int:
    """Print the typed IR of the entry file's functions and constants (what a backend sees)."""
    from . import ir

    if _native_eval_wanted(args) and args.path != "-":
        from . import native
        try:
            got = native.command(["--ir", str(Path(args.path).resolve()), str(native.STDLIB), "--name", args.path],
                                 log=lambda m: print(m, file=sys.stderr))
        except (native.NativeUnavailable, native.NotCompiled):
            got = None
        if got is not None and got.code != 3:  # 3: what device.dp does not lower yet
            sys.stdout.write(got.out)
            sys.stderr.write(got.errors)
            return got.code
    result = check_file(args.path)
    _print_diags(result)
    if not result.ok or result.checker is None:
        return 1
    syms = [s for s in result.checker.symbols if s.kind in ("fn", "const") and result.in_entry(s)]
    print(ir.dump(ir.lower(result.checker, syms)), end="")
    return 0


def cmd_compile(args) -> int:
    """Compile the entry file's core-language functions and constants to C++ (header-only)."""
    import shutil
    import subprocess
    import tempfile
    from pathlib import Path

    from . import cpp, ir
    from .evaluator import EnumVal, RecordVal

    result = check_file(args.path)
    _print_diags(result)
    if getattr(args, "program", False):  # a program for the host computer (item 178d)
        from .cpp_host import NotCompiled, build_program

        if not result.ok:
            return 1
        out_dir = Path(args.out) if args.out else Path(args.path).resolve().parent / "build"
        if not getattr(args, "python", False):  # the compiler written in Da Ponte, built for this computer (item 178)
            from . import native

            try:
                exe = native.build(Path(args.path), out_dir, Path(args.path).stem,
                                   log=lambda m: print(m, file=sys.stderr))
                print(f"  wrote {exe} (and {Path(exe).with_suffix('.cpp').name}, vy_host.hpp), by the native compiler")
                return 0
            except native.NotCompiled as err:
                for line in err.lines:
                    print(line, file=sys.stderr)
                return 1
            except native.NativeUnavailable as why:
                print(f"note: the native compiler is not available ({why}); using the Python back end", file=sys.stderr)
        try:
            exe = build_program(result, out_dir, Path(args.path).stem)
        except NotCompiled as err:
            print(f"error: {err}", file=sys.stderr)
            return 1
        print(f"  wrote {exe} (and {Path(exe).with_suffix('.cpp').name}, vy_host.hpp)")
        return 0
    if not result.ok or result.checker is None:
        return 1
    if args.check and args.target != "js" and _native_eval_wanted(args):
        # the check written in Da Ponte (item 178): the device code written, compiled with a program that prints its
        # constants and compared with the evaluator in Da Ponte; a source either leaves to Python exits 3
        import os

        from . import native

        out = Path(args.out) if args.out else Path(args.path).parent / "build"
        folder = str(out) if str(out).endswith(os.sep) else str(out) + os.sep
        if args.target == "java":
            tools = [shutil.which("javac"), shutil.which("java")]
            middle = [folder, args.package or "", str(args.path)] + tools
        else:
            tools = [shutil.which("g++") or shutil.which("clang++")]
            middle = [folder] + tools + [str(args.path)]
        if all(x is not None for x in tools):
            out.mkdir(parents=True, exist_ok=True)
            try:
                got = native.evaluate(Path(args.path), mode="--java-check" if args.target == "java" else "--device-check",
                                      middle=[str(x) for x in middle], log=lambda m: print(m, file=sys.stderr))
                if got.code != 3:
                    print(got.out, end="")
                    print(got.errors, end="", file=sys.stderr)
                    return 0 if got.code == 0 else 1
            except native.NativeUnavailable:
                pass
    if args.target == "cpp" and not args.check and not getattr(args, "python", False):
        # the device back end written in Da Ponte (item 178l); a constant only the host can work out yet (the
        # evaluator in Da Ponte is still to come) leaves this source to the Python back end
        from . import native

        try:
            for line in native.device(Path(args.path), Path(args.out) if args.out else Path(args.path).parent / "build",
                                      log=lambda m: print(m, file=sys.stderr)):
                print(line)
            return 0
        except native.NotCompiled as err:
            if not all(x.startswith("NOT_COMPILED ") for x in err.lines):
                for line in err.lines:
                    print(line, file=sys.stderr)
                return 1
        except native.NativeUnavailable:
            pass
    if args.target == "java" and not args.check and not getattr(args, "python", False):
        # the Java back end written in Da Ponte (item 178); a constant only the host can work out leaves this source
        # to the Python back end (exit 3)
        import os

        from . import native

        out = Path(args.out) if args.out else Path(args.path).parent / "build"
        out.mkdir(parents=True, exist_ok=True)
        folder = str(out) if str(out).endswith(os.sep) else str(out) + os.sep
        try:
            code = native.java(Path(args.path), folder, args.package or "", str(args.path),
                               log=lambda m: print(m, file=sys.stderr))
            if code != 3:
                return 0 if code == 0 else 1
        except native.NativeUnavailable:
            pass
    if args.target == "js" and not args.check and not getattr(args, "python", False):
        # the JavaScript back end written in Da Ponte; a constant only the host can work out leaves this source to
        # the Python back end (exit 3)
        import os

        from . import native

        out = Path(args.out) if args.out else Path(args.path).parent / "build"
        out.mkdir(parents=True, exist_ok=True)
        folder = str(out) if str(out).endswith(os.sep) else str(out) + os.sep
        try:
            code = native.js(Path(args.path), folder, str(args.path), log=lambda m: print(m, file=sys.stderr))
            if code != 3:
                return 0 if code == 0 else 1
        except native.NativeUnavailable:
            pass
    syms = [s for s in result.checker.symbols if s.kind in ("fn", "const") and result.in_entry(s)]
    prog = ir.lower(result.checker, syms)
    stem = Path(args.path).stem
    out = Path(args.out) if args.out else Path(args.path).parent / "build"
    out.mkdir(parents=True, exist_ok=True)
    if args.target == "java":
        return _compile_java(args, result, prog, stem, out)
    if args.target == "js":
        return _compile_js(args, result, prog, stem, out)
    header = out / f"{stem}.hpp"
    written = [(out / "daponte_runtime.hpp", cpp.RUNTIME), (header, cpp.generate(prog, header.name))]
    if prog.messages:  # the words the device's message numbers stand for, for the host to print
        written.append((out / f"{stem}.messages.json", cpp.messages_json(prog)))
    for path, text in written:
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(text, encoding="utf-8", newline="\n")
        tmp.replace(path)
        print(f"wrote {path}")
    print(f"{len(prog.functions)} function(s), {len(prog.constants)} constant(s) compiled"
          + (f"; {len(prog.skipped)} host-only declaration(s) left out" if prog.skipped else ""))
    for name, (reason, span) in prog.skipped.items():
        print(f"  host only: {name}: {reason}")
    if not args.check:
        return 0

    # Differential check: build the C++ with a harness and compare every value with Da Ponte's interpreter.
    compiler = shutil.which("g++") or shutil.which("clang++")
    if compiler is None:
        print("--check needs g++ or clang++ on PATH", file=sys.stderr)
        return 1
    ev = evaluate(result)
    expected: dict[str, float] = {}

    def flat(name, v):
        if isinstance(v, Q):
            expected[name] = v.n
        elif isinstance(v, bool):
            expected[name] = 1.0 if v else 0.0
        elif isinstance(v, EnumVal):
            expected[name] = float([x.name for x in v.decl.node.variants].index(v.variant))
        elif isinstance(v, RecordVal):
            for f, fv in v.fields.items():
                flat(f"{name}.{f}", fv)
        elif isinstance(v, OptVal):
            expected[f"{name}.has"] = 1.0 if v.present else 0.0
            if v.present:
                flat(f"{name}.value", v.value)
        elif isinstance(v, ResVal):
            expected[f"{name}.ok"] = 1.0 if v.ok else 0.0
            flat(f"{name}.value" if v.ok else f"{name}.error", v.value)

    for s, v in ev.values:
        if s.qualified in prog.constants:
            flat(s.qualified, v)
    with tempfile.TemporaryDirectory() as tmp:
        main = Path(tmp) / "check.cpp"
        main.write_text(cpp.harness(prog, str(header.resolve()).replace("\\", "/")), encoding="utf-8")
        exe = Path(tmp) / "check.exe"
        build = subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I", str(out), str(main),
                                "-o", str(exe)], capture_output=True, text=True)
        if build.returncode != 0:
            print("the generated C++ did not compile:\n" + build.stderr, file=sys.stderr)
            return 1
        run = subprocess.run([str(exe)], capture_output=True, text=True)
    got = {}
    for line in run.stdout.splitlines():
        k, _, v = line.partition("=")
        got[k] = float(v)
    bad = [k for k, v in expected.items() if k not in got or abs(got[k] - v) > 1e-9 * max(1.0, abs(v))]
    for k in bad:
        print(f"  MISMATCH {k}: Da Ponte {expected[k]!r}, C++ {got.get(k)!r}", file=sys.stderr)
    print(f"check: compiled with {Path(compiler).name} (-Wall -Wextra -Werror); "
          f"{len(expected) - len(bad)}/{len(expected)} values match Da Ponte")
    return 1 if bad else 0


def _expected_values(result, prog, skip=()) -> dict:
    """Every numeric/Bool/enum leaf of the compiled constants, from Da Ponte's interpreter."""
    from .evaluator import EnumVal, RecordVal

    ev = evaluate(result)
    expected: dict[str, float] = {}

    def flat(name, v):
        if isinstance(v, Q):
            expected[name] = v.n
        elif isinstance(v, bool):
            expected[name] = 1.0 if v else 0.0
        elif isinstance(v, EnumVal):
            expected[name] = float([x.name for x in v.decl.node.variants].index(v.variant))
        elif isinstance(v, RecordVal):
            for f, fv in v.fields.items():
                flat(f"{name}.{f}", fv)

    for s, v in ev.values:
        if s.qualified in prog.constants and s.qualified not in skip:
            flat(s.qualified, v)
    return expected


def _compile_java(args, result, prog, stem: str, out) -> int:
    """`daponte compile --target java`: one Java 8 class (FTC SDK compatible); --check compiles and compares it."""
    import shutil
    import subprocess
    import tempfile
    from pathlib import Path

    from . import java

    cls = "".join(p[:1].upper() + p[1:] for p in stem.replace("-", "_").split("_") if p) or "DaPonte"
    text, skipped = java.generate(prog, cls, args.package, f"{stem}.dp")
    path = out / f"{cls}.java"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(path)
    print(f"wrote {path}")
    print(f"{len(prog.functions)} function(s), {len(prog.constants)} constant(s) lowered"
          + (f"; {len(skipped)} declaration(s) not translated (listed at the end of the file)" if skipped else ""))
    if not args.check:
        return 0
    javac, jvm = shutil.which("javac"), shutil.which("java")
    if javac is None or jvm is None:
        print("--check needs javac and java on PATH", file=sys.stderr)
        return 1
    expected = _expected_values(result, prog, skipped)
    with tempfile.TemporaryDirectory() as tmpd:
        src = Path(tmpd) / f"{cls}.java"
        src.write_text(text.replace(f"package {args.package};", "") if args.package else text, encoding="utf-8")
        (Path(tmpd) / f"{cls}Check.java").write_text(java.harness(prog, cls, skipped), encoding="utf-8")
        build = subprocess.run([javac, "--release", "8", "-Xlint:-options", "-Werror", "-d", tmpd,
                                str(src), str(Path(tmpd) / f"{cls}Check.java")], capture_output=True, text=True)
        if build.returncode != 0:
            print("the generated Java did not compile:\n" + build.stderr, file=sys.stderr)
            return 1
        run = subprocess.run([jvm, "-cp", tmpd, f"{cls}Check"], capture_output=True, text=True)
    got = {}
    for line in run.stdout.splitlines():
        k, _, v = line.partition("=")
        got[k] = float(v)
    bad = [k for k, v in expected.items() if k not in got or abs(got[k] - v) > 1e-9 * max(1.0, abs(v))]
    for k in bad:
        print(f"  MISMATCH {k}: Da Ponte {expected[k]!r}, Java {got.get(k)!r}", file=sys.stderr)
    print(f"check: compiled with javac --release 8 (-Werror); {len(expected) - len(bad)}/{len(expected)} values match Da Ponte")
    return 1 if bad else 0


def _compile_js(args, result, prog, stem: str, out) -> int:
    """`daponte compile --target js`: one JavaScript module; --check runs it with Node and compares every value."""
    import shutil
    import subprocess
    import tempfile
    from pathlib import Path

    from . import js

    text = js.generate(prog, f"{stem}.dp")
    path = out / f"{stem}.js"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(path)
    print(f"wrote {path}")
    print(f"{len(prog.functions)} function(s), {len(prog.constants)} constant(s) compiled"
          + (f"; {len(prog.skipped)} host-only declaration(s) left out" if prog.skipped else ""))
    if not args.check:
        return 0
    node = shutil.which("node")
    if node is None:
        print("--check needs node on PATH", file=sys.stderr)
        return 1
    expected = _expected_values(result, prog, prog.skipped)
    with tempfile.TemporaryDirectory() as tmpd:
        (Path(tmpd) / "package.json").write_text('{"type": "module"}', encoding="utf-8")
        (Path(tmpd) / f"{stem}.js").write_text(text, encoding="utf-8")
        (Path(tmpd) / "check.js").write_text(js.harness(prog, f"{stem}.js"), encoding="utf-8")
        run = subprocess.run([node, str(Path(tmpd) / "check.js")], capture_output=True, text=True)
    if run.returncode != 0:
        print("the generated JavaScript did not run:\n" + run.stderr, file=sys.stderr)
        return 1
    got: dict = {}
    for line in run.stdout.splitlines():
        k, _, v = line.partition("=")
        got[k] = int(v) if v.lstrip("-").isdigit() else float(v)

    def same(want, have) -> bool:
        if isinstance(want, int) and not isinstance(want, bool) and isinstance(have, int):
            return want == have  # an Int is exact in JavaScript too (a BigInt)
        return abs(have - want) <= 1e-9 * max(1.0, abs(want))

    bad = [k for k, v in expected.items() if k not in got or not same(v, got[k])]
    for k in bad:
        print(f"  MISMATCH {k}: Da Ponte {expected[k]!r}, JavaScript {got.get(k)!r}", file=sys.stderr)
    print(f"check: ran with node; {len(expected) - len(bad)}/{len(expected)} values match Da Ponte")
    return 1 if bad else 0


def cmd_resolve(args) -> int:
    """Search each unresolved or stale `choose` and record the result in daponte.choices (spec 9.11)."""
    from . import choices as ch

    if _native_eval_wanted(args):
        from pathlib import Path

        from . import native
        try:
            got = native.evaluate(Path(args.path), mode="--resolve",
                                  middle=(["--all"] if args.all else []) + (["--keep-stale"] if args.keep_stale else []),
                                  name=args.path, log=lambda m: print(m, file=sys.stderr))
        except (native.NativeUnavailable, native.NotCompiled):
            got = None
        if got is not None and got.code != 3:  # 3: a search, budget or value the compiler in Da Ponte leaves to Python
            sys.stdout.write(got.out)
            sys.stderr.write(got.errors)
            return got.code
    result = check_file(args.path, resolving=True)
    _print_diags(result)
    if not result.ok or result.checker is None:
        return 1
    if not result.checker.chooses:
        print("no choose expressions in this program")
        return 0
    try:
        recorded, outcomes = ch.resolve(result, only_stale=not args.all, keep_stale=args.keep_stale)
    except DaPonteError as err:  # a value the search needs fails
        print(err.diagnostic.render(), file=sys.stderr)
        return 1
    for o in outcomes:
        for line in o.lines:
            print(line, file=sys.stdout if o.ok else sys.stderr)
    assert result.choices_path is not None
    ch.save(result.choices_path, recorded)
    print(f"wrote {result.choices_path}")
    return 0 if all(o.ok for o in outcomes) else 1


def cmd_setup(args) -> int:
    from pathlib import Path

    from . import clibs

    # the compiler written in Da Ponte (item 178m) sets it up; it asks this Python where pip put the package
    code = _native_command(args, ["--setup", args.library, sys.executable, str(Path(__file__).resolve().parent / "runtime")])
    if code is not None:
        return code
    try:
        for line in clibs.LIBRARIES[args.library]():
            print(line)
    except LookupError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


def cmd_annotations(args) -> int:
    backends = [b for b in ("cad", "sim") if ann.is_supported(b)]
    code = _native_command(args, ["--annotations", ",".join(backends)])
    if code is not None:
        return code
    print("Annotation catalog (spec Section 4, revision 1.0)\n")
    for cat in ("domain", "role"):
        print(f"{cat} annotations")
        for spec in ann.CATALOG.values():
            if spec.category != cat:
                continue
            status = "supported" if ann.is_supported(spec.name) else f"planned {spec.milestone}"
            first = " ★" if spec.first_edition else ""
            print(f"  @{spec.name:<11} {status:<13} {spec.owns}{first}")
        print()
    print("★ = first edition (spec 4.4)")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Runs the command in a thread with a large stack (256 MB, as the native compiler has 512 MB), so a source
    nested deeply, or a long chain like `"a" + "b" + ...`, does not reach Python's own limits (item 179a)."""
    import threading

    got: dict = {}

    def work() -> None:
        try:
            got["code"] = _main(argv)
        except BaseException as err:  # noqa: BLE001 - handed to the caller as it was raised
            got["error"] = err

    sys.setrecursionlimit(max(sys.getrecursionlimit(), 1_000_000))
    old = threading.stack_size()
    threading.stack_size(256 * 1024 * 1024 - 4096)
    try:
        t = threading.Thread(target=work, daemon=True)
        t.start()
    finally:
        threading.stack_size(old)
    while t.is_alive():
        t.join(0.25)  # in steps, so Ctrl-C still reaches this thread
    if "error" in got:
        raise got["error"]
    return got["code"]


def _main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    p = argparse.ArgumentParser(prog="daponte", description="Da Ponte unified robotics language")
    p.add_argument("--version", action="version", version=f"daponte {__version__} (spec revision 1.0)")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check", help="parse and check a file without evaluating it")
    c.add_argument("path", nargs="?", default=".",
                   help="file to check, a package folder (its entry; default: .), or - to read source from stdin")
    c.add_argument("--format", choices=["text", "json"], default="text")
    c.add_argument("--name", help="file name to report when reading from stdin")
    c.add_argument("--python", action="store_true", help="check with the Python checker instead of the one written in Da Ponte")
    c.set_defaults(fn=cmd_check)

    e = sub.add_parser("eval", help="check, then elaborate constants and print exported values")
    e.add_argument("path", nargs="?", default=".", help="a .dp file, or a package folder (its entry; default: .)")
    e.add_argument("--all", action="store_true", help="also show non-exported constants")
    e.add_argument("--monte-carlo", type=int, metavar="SAMPLES", default=0,
                   help="also report the monte_carlo tolerance method with this many samples (spec 6.8)")
    e.add_argument("--seed", type=int, default=1, help="random seed for --monte-carlo (default 1; always reported)")
    e.add_argument("--distribution", choices=("uniform", "normal"), default="uniform",
                   help="how --monte-carlo samples each tolerance band (default uniform)")
    e.add_argument("--python", action="store_true",
                   help="work the constants out with the Python evaluator, not the one written in Da Ponte")
    e.set_defaults(fn=cmd_eval)

    rs = sub.add_parser("resolve", help="search each unresolved or stale `choose` and record it in daponte.choices")
    rs.add_argument("path")
    rs.add_argument("--all", action="store_true", help="re-resolve every choose, not only unresolved or stale ones")
    rs.add_argument("--keep-stale", action="store_true",
                    help="keep stale recorded values under the exploratory policy instead of re-resolving")
    rs.add_argument("--python", action="store_true", help="resolve with the Python compiler instead of the one in Da Ponte")
    rs.set_defaults(fn=cmd_resolve)

    te = sub.add_parser("teach", help="turn a recorded demonstration into new @motion source (spec 11.7)")
    te.add_argument("--input", required=True, help="the run log (.vlog) of the demonstration")
    te.add_argument("--robot", required=True, help="the robot constant, e.g. m.arm")
    te.add_argument("--into", required=True, help="the new source file to write (never overwritten)")
    te.add_argument("path", nargs="?", default=".", help="the file or package declaring the robot (default: .)")
    te.add_argument("--tolerance-deg", type=float, default=2.0, help="fitting tolerance per joint (default 2)")
    te.add_argument("--dwell-s", type=float, default=0.5, help="pauses at least this long split segments")
    te.add_argument("--draft", action="store_true", help="write even if checks fail, labelled as a draft")
    te.add_argument("--cross-revision", action="store_true", help="allow a recording of another model revision")
    te.add_argument("--python", action="store_true", help="teach with the Python compiler instead of the one in Da Ponte")
    te.set_defaults(fn=cmd_teach)

    df = sub.add_parser("diff", help="compare a model trace with a recording (spec 16.7)")
    df.add_argument("model", help="the simulated or predicted run log")
    df.add_argument("recording", help="the recorded run log")
    df.add_argument("--tolerance-deg", type=float, default=1.0, help="largest |Δposition| that passes (default 1)")
    df.add_argument("--cross-revision", action="store_true", help="compare different revisions, labelled")
    df.add_argument("--python", action="store_true", help="compare with the compiler written in Python")
    df.set_defaults(fn=cmd_diff)

    dp = sub.add_parser("deploy", help="build, install and activate a deployment bundle (spec 11.6)")
    dp.add_argument("path", help="the .dp file declaring the bundle and target")
    dp.add_argument("--bundle", required=True, help="the bundle constant, e.g. deployment.bench")
    dp.add_argument("--target", required=True, help="the installed target constant, e.g. deployment.desk_arm")
    dp.add_argument("--python", action="store_true", help="deploy with the Python compiler instead of the one in Da Ponte")
    dp.add_argument("--out", help="where to build the bundle (default: <package>/build/deploy/<name>)")
    dp.add_argument("--install", help="install the built bundle into this folder (does not activate)")
    dp.add_argument("--activate", action="store_true", help="make the installed bundle the active one")
    dp.set_defaults(fn=cmd_deploy)

    xp = sub.add_parser("extension", help="extension packages: list, activate or deactivate plugins (spec 14)")
    xps = xp.add_subparsers(dest="ext_command", required=True)
    xl = xps.add_parser("list", help="extension packages here and among the dependencies, with their status")
    xl.add_argument("path", nargs="?", default=".")
    xl.add_argument("--python", action="store_true", help="list with the Python compiler instead of the one in Da Ponte")
    xl.set_defaults(fn=cmd_extension)
    for verb, what in (("activate", "allow this plugin revision to run"), ("deactivate", "stop it running")):
        xa = xps.add_parser(verb, help=what)
        xa.add_argument("name", help="the extension's package name")
        xa.add_argument("path", nargs="?", default=".")
        xa.add_argument("--python", action="store_true", help="use the Python compiler instead of the one in Da Ponte")
        xa.set_defaults(fn=cmd_extension)

    pc = sub.add_parser("pcb", help="board snapshots from a PCB tool (spec 10.8)")
    pcs = pc.add_subparsers(dest="pcb_command", required=True)
    pr = pcs.add_parser("refresh", help="read a .kicad_pcb file and publish a snapshot (never edits the source)")
    pr.add_argument("source", help="the .kicad_pcb file")
    pr.add_argument("--out", required=True, help="the snapshot folder to (re)write")
    pr.add_argument("--board-id", dest="board_id", help="the board's stable ID (default: the file name)")
    pr.add_argument("--python", action="store_true", help="refresh with the Python compiler instead of the one in Da Ponte")
    pr.set_defaults(fn=cmd_pcb)

    i = sub.add_parser("impact", help="show what depends on a constant, optionally with a new value")
    i.add_argument("path")
    i.add_argument("name", help="constant name, e.g. forearm_length or arm.forearm_length")
    i.add_argument("--to", help="proposed new value, e.g. '220 mm ± 0.1 mm'")
    i.add_argument("--format", choices=["text", "json"], default="text",
                   help="json: the machine-readable report (schema daponte.impact/1)")
    i.add_argument("--python", action="store_true", help="work it out with Python instead of the compiler written in Da Ponte")
    i.set_defaults(fn=cmd_impact)

    vw = sub.add_parser("view", help="turn a part or assembly in the browser (only that model is built)")
    vw.add_argument("path", nargs="?", default=".", help="a .dp file, or the package folder (default: .)")
    vw.add_argument("--export", help="which part or assembly (default: the first assembly, else the first part)")
    vw.add_argument("--out", help="output folder (default: <package>/build)")
    vw.add_argument("--no-open", action="store_true", help="write the page without opening it")
    vw.add_argument("--solidworks", action="store_true",
                    help="an FEA study or map: also as a SolidWorks assembly of colour bands (needs SolidWorks)")
    vw.add_argument("--bands", type=int, default=10, help="with --solidworks: how many colour bands (default 10)")
    vw.add_argument("--python", action="store_true", help="view with the Python evaluator, not the compiler written in Da Ponte")
    vw.set_defaults(fn=cmd_view)

    dg = sub.add_parser("diagram", help="draw the robot's system diagrams (sch.system) and open them")
    dg.add_argument("path", nargs="?", default=".", help="a .dp file, or the package folder (default: .)")
    dg.add_argument("--out", help="output folder (default: <package>/build)")
    dg.add_argument("--no-open", action="store_true", help="write the SVGs without opening them")
    dg.add_argument("--python", action="store_true",
                    help="draw with the Python evaluator, not the one written in Da Ponte")
    dg.set_defaults(fn=cmd_diagram)

    b = sub.add_parser("build", help="build artifacts: public parts, robots and CNC jobs, or one --target")
    b.add_argument("path", nargs="?", default=".", help="a .dp file, or the package folder (default: .)")
    b.add_argument("--target", help="build this [targets.NAME] from daponte.toml")
    b.add_argument("--out", help="output folder (default: <package>/build, or <package>/build/<target>)")
    b.add_argument("--format", help="comma-separated: stl, step, 3mf, solidworks (native files, saved by SolidWorks if installed; default: stl,step, or the target's formats)")
    b.add_argument("--policy", help="check this [provenance.NAME] policy from daponte.toml before writing anything")
    b.add_argument("--clean", action="store_true", help="ignore the build cache and rebuild everything")
    b.add_argument("--release", action="store_true",
                   help="refuse to build anything that depends on synthetic (made-up) data")
    b.add_argument("--python", action="store_true",
                   help="build with the Python evaluator, not the one written in Da Ponte")
    b.set_defaults(fn=cmd_build)

    rm = sub.add_parser("ros-msg", help="ROS 2 message types (.msg files) as Da Ponte records")
    rm.add_argument("files", nargs="+", help="the .msg files")
    rm.add_argument("--out", required=True, help="the .dp file to write")
    rm.add_argument("--module", default="msgs", help="the module's name (default: msgs)")
    rm.add_argument("--python", action="store_true", help="convert them with Python instead of the compiler written in Da Ponte")
    rm.set_defaults(fn=cmd_ros_msg)

    dbg = sub.add_parser("debug", help="the step-through debugger, speaking the Debug Adapter Protocol on stdin and "
                                       "stdout (VS Code starts it)")
    dbg.add_argument("--python", action="store_true", help="debug with the Python evaluator, not the native compiler")
    dbg.set_defaults(fn=cmd_debug)

    rn = sub.add_parser("run", help="run a program's main (a .dp file and its arguments), or evaluate one "
                                    "[targets.NAME] export and report it (--target)")
    rn.add_argument("path", nargs="?", default=".", help="a program's .dp file, or the package folder or a file "
                                                         "in it (default: .)")
    rn.add_argument("--target", help="a target from daponte.toml; without it, the file's `main` runs")
    rn.add_argument("--view", action="store_true", help="open a robot target in MuJoCo's viewer")
    rn.add_argument("--python", action="store_true",
                    help="run the program in the Python evaluator, not built by the native compiler")
    rn.add_argument("program_args", nargs="*", help="for a program: the arguments `main` receives (after -- if one starts with -)")
    rn.set_defaults(fn=cmd_run)

    xp = sub.add_parser("explain", help="explain a diagnostic code, a declaration, or a built artifact")
    xp.add_argument("what", help="a code (KEEPOUT_VIOLATION), a name (forearm_length), or an artifact file")
    xp.add_argument("path", nargs="?", default=".", help="the .dp file or package for a name (default: .)")
    xp.add_argument("--python", action="store_true", help="explain with Python instead of the compiler written in Da Ponte")
    xp.set_defaults(fn=cmd_explain)

    ls = sub.add_parser("lsp", help="run the language server on stdin/stdout (for editors)")
    ls.add_argument("--python", action="store_true", help="serve with Python instead of the compiler written in Da Ponte")
    ls.set_defaults(fn=cmd_lsp)

    ins = sub.add_parser("inspect", help="show a built artifact's metadata and check its files")
    ins.add_argument("artifact", help="an artifact file or its .meta.json")
    ins.add_argument("--python", action="store_true", help="inspect it with Python instead of the compiler written in Da Ponte")
    ins.set_defaults(fn=cmd_inspect)

    dc = sub.add_parser("docs", help="write API docs from signatures and /// comments")
    dc.add_argument("path", nargs="?", default=".", help="a .dp file or a package folder (default: .)")
    dc.add_argument("--out", help="output folder (default: <package>/build/docs)")
    dc.add_argument("--format", choices=["md", "html"], default="md")
    dc.add_argument("--python", action="store_true", help="write them with Python instead of the compiler written in Da Ponte")
    dc.set_defaults(fn=cmd_docs)

    pl = sub.add_parser("pull", help="write dimensions changed in SolidWorks back into the .dp file it was built from")
    pl.add_argument("doc", help="the .SLDPRT or .SLDASM that daponte build --format solidworks wrote")
    pl.add_argument("--source", help="the .dp file to write into (default: the document's Da Ponte source property)")
    pl.add_argument("--python", action="store_true", help="pull with Python instead of the compiler written in Da Ponte")
    pl.set_defaults(fn=cmd_pull)

    im = sub.add_parser("import", help="write a part from another CAD program (a STEP file) as Da Ponte source")
    im.add_argument("step", help="the .step or .stp file: one part, or a whole assembly (a file of its parts and "
                    "one placing them); or a SolidWorks .sldprt, or an Onshape Part Studio's URL")
    im.add_argument("--out", help="the .dp file to write (default: beside the STEP file)")
    im.add_argument("--cnc", action="store_true", help="also write PART_cnc.dp beside each part: a 3-axis milling "
                    "job for it, a start to edit (an existing one is kept)")
    im.add_argument("--module", help="the module's name (default: from the file's name)")
    im.add_argument("--part", help="the part constant's name (default: from the file's name)")
    im.add_argument("--force", action="store_true", help="replace the .dp file if it exists (else a file written "
                    "by an earlier import is updated: the CAD changes carried in, your edits kept)")
    im.add_argument("--time", type=float, default=300.0, metavar="SECONDS",
                    help="how long to look for an exact way of writing the part before keeping it as the STEP "
                         "file's solid (default 300)")
    im.set_defaults(fn=cmd_import)

    sy = sub.add_parser("sync", help="keep a STEP file and the Da Ponte source made from it one design, both ways")
    sy.add_argument("step", help="the .step or .stp file the CAD program writes and reads")
    sy.add_argument("--out", help="the .dp file (default: beside the STEP file)")
    sy.add_argument("--once", action="store_true", help="sync once and stop, instead of watching both files")
    sy.add_argument("--time", type=float, default=300.0, metavar="SECONDS",
                    help="how long an import may look for an exact way of writing the part (default 300)")
    sy.set_defaults(fn=cmd_sync)

    fm = sub.add_parser("fmt", help="rewrite .dp files in the canonical layout (comments and meaning kept)")
    fm.add_argument("paths", nargs="*", default=["."], help="files or folders (default: .)")
    fm.add_argument("--check", action="store_true", help="change nothing; exit 1 if any file would change")
    fm.add_argument("--python", action="store_true", help="lay the files out with the Python formatter, not the one written in Da Ponte")
    fm.set_defaults(fn=cmd_fmt)

    ts = sub.add_parser("test", help="run @test modules: each check is pass, fail or unknown")
    ts.add_argument("path", nargs="?", default=".", help="a .dp file, or a package folder (default: .)")
    ts.add_argument("-v", "--verbose", action="store_true", help="also list the tests that passed")
    ts.add_argument("--python", action="store_true",
                    help="work the tests out with the Python evaluator, not the one written in Da Ponte")
    ts.set_defaults(fn=cmd_test)

    ini = sub.add_parser("init", help="create a new package from a template (never replaces a project)")
    ini.add_argument("name", help="package name, e.g. arm-kit")
    ini.add_argument("--library", action="store_true", help="a library (default: an application)")
    ini.add_argument("--dir", help="folder to create it in (default: ./NAME)")
    ini.add_argument("--python", action="store_true", help="write it with Python instead of the compiler written in Da Ponte")
    ini.set_defaults(fn=cmd_init)

    pk = sub.add_parser("package", help="package authoring: check or pack")
    pk.add_argument("action", choices=["check", "pack"])
    pk.add_argument("path", nargs="?", default=".")
    pk.add_argument("--python", action="store_true", help="check it with Python instead of the compiler written in Da Ponte")
    pk.set_defaults(fn=cmd_package)

    lk = sub.add_parser("lock", help="write daponte.lock: every resolved dependency with its digest")
    lk.add_argument("path", nargs="?", default=".")
    lk.add_argument("--check", action="store_true", help="compare the current resolution with daponte.lock")
    lk.add_argument("--python", action="store_true", help="resolve with the Python loader, not the compiler written in Da Ponte")
    lk.set_defaults(fn=cmd_lock)

    tl = sub.add_parser("targets", help="list the targets daponte.toml declares")
    tl.add_argument("path", nargs="?", default=".")
    tl.add_argument("--python", action="store_true", help="list them with Python instead of the compiler written in Da Ponte")
    tl.set_defaults(fn=cmd_targets)

    r = sub.add_parser("ir", help="print the typed intermediate representation a backend receives")
    r.add_argument("path")
    r.add_argument("--python", action="store_true", help="lower it with Python instead of the compiler written in Da Ponte")
    r.set_defaults(fn=cmd_ir)

    cc = sub.add_parser("compile", help="compile core-language functions and constants to C++")
    cc.add_argument("path")
    cc.add_argument("--target", default="cpp", choices=["cpp", "java", "js"],
                    help="cpp: a header-only C++ file; java: one Java 8 class (FTC SDK compatible); "
                         "js: one JavaScript module (web pages, dashboards, simulators)")
    cc.add_argument("--package", help="Java package for --target java, e.g. org.firstinspires.ftc.teamcode")
    cc.add_argument("--out", help="output folder (default: build/ next to the file)")
    cc.add_argument("--check", action="store_true",
                    help="build the C++ with g++ and check every value against Da Ponte's interpreter")
    cc.add_argument("--program", action="store_true",
                    help="a whole program (its main) for this computer: C++17 built with g++ into an executable, by "
                         "the compiler written in Da Ponte")
    cc.add_argument("--python", action="store_true",
                    help="use the Python back end instead of the native compiler (the compiler written in Da Ponte)")
    cc.set_defaults(fn=cmd_compile)

    a = sub.add_parser("annotations", help="list the annotation catalog and its status")
    a.add_argument("--python", action="store_true", help="list it with Python instead of the compiler written in Da Ponte")
    a.set_defaults(fn=cmd_annotations)

    su = sub.add_parser("setup", help="set up a C library for @native modules (into the Da Ponte home's c/ folder)")
    su.add_argument("library", choices=["gmsh", "lapack", "mujoco", "occt"],
                    help="gmsh: Gmsh's C API, from pip install gmsh; lapack: numpy's OpenBLAS, for the evaluator in "
                    "Da Ponte's numeric worker; mujoco: MuJoCo, from pip install mujoco, for its simulation worker; occt: "
                    "the headers of the Open CASCADE inside Gmsh, for its CAD and mesh workers")
    su.add_argument("--python", action="store_true", help="set it up with Python instead of the compiler written in Da Ponte")
    su.set_defaults(fn=cmd_setup)

    args = p.parse_args(argv)
    problem = _unreadable_source(args)
    if problem:
        print("error: " + problem, file=sys.stderr)
        return 1
    return args.fn(args)


# Commands whose path must be one source file; the others also take a package's folder.
_ONE_FILE = {"run", "ir", "compile", "resolve", "impact"}  # check and eval take a package folder for its entry


def _unreadable_source(args) -> str:
    """Why the source a command was given cannot be read (missing, a folder where a file belongs, not UTF-8),
    or "" when it can: said before either compiler starts, so neither meets it as a traceback (item 179a)."""
    from pathlib import Path

    path = getattr(args, "path", None)
    if not isinstance(path, str) or path == "-":
        return ""
    f = Path(path)
    if not f.exists():
        return f"{path}: no such file or folder"
    if f.is_dir():
        one_file = args.cmd in _ONE_FILE and not (args.cmd == "run" and getattr(args, "target", None))
        return f"{path} is a folder; give a .dp file" if one_file else ""
    if f.suffix in (".dp", ".vey"):
        try:
            f.read_bytes().decode("utf-8")
        except UnicodeDecodeError as err:
            return f"{path} is not UTF-8 text (byte {err.start}); Da Ponte source files are UTF-8"
        except OSError as err:
            return f"{path} cannot be read: {err.strerror}"
    return ""


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
