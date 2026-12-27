"""Packages, manifests and multi-file programs (spec Section 12).

The loader turns an entry file into a *program*: every source file reachable
through `import`, each parsed into one root module (a compilation unit).

Import forms (spec 12.4):
    import self.geometry as geometry;   -> <source_root>/geometry.dp
    import self.parts.arm as arm;       -> <source_root>/parts/arm.dp
    import robot_math as math;          -> entry module of dependency `robot_math`
    import robot_math.geometry as g;    -> member `geometry` of that entry module (must be exported)
    import std.cad as cad;              -> standard library (handled by the checker)

A package is found by searching upward from the entry file for `daponte.toml`.
Without a manifest, the entry file's directory acts as an implicit package
whose source root is that directory and which has no dependencies.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .diagnostics import DiagnosticBag, DaPonteError
from .parser import parse_source
from .source import SourceFile, Span, named
from .syntax import Import, Module

MANIFEST = "daponte.toml"
STDLIB = Path(__file__).parent / "stdlib"  # standard-library modules written in Da Ponte
SUPPORTED_EDITIONS = {"robotics-1"}
PACKAGE_KEYS = {"name", "version", "edition", "entry", "license", "source_root", "description", "kind"}
PACKAGE_NAME = re.compile(r"^[a-z][a-z0-9_-]*$")
TOP_KEYS = {"package", "dependencies", "assets", "targets", "provenance", "limits", "extension"}
LIMIT_KEYS = {"loop_steps": (1, 10**9), "call_depth": (1, 10**5), "choose_budget": (1, 10**7),
              # 1: a native program's numbers follow IEEE (an inf or a nan is handed on) rather than stopping where the
              # evaluator stops; for a program ported from code that relies on them (the compiler written in Da Ponte)
              "ieee_floats": (0, 1)}
POLICY_KEYS = {"forbid", "require", "waiver"}
TARGET_KEYS = {"kind", "entry", "export", "formats", "provenance"}
TARGET_KINDS = {"cad": "a Part", "simulation": "a robot", "manufacturing": "a CNC job", "firmware": "a module"}
CAD_FORMATS = {"stl", "step", "3mf", "solidworks"}  # solidworks: native files, saved by SolidWorks
PROVENANCE_PATTERNS = {"authored", "synthetic", "catalog", "measured", "fitted", "fitted:sim", "fitted:bench",
                       "fitted:hardware", "inferred"}


def _exact_case(root, names: list) -> bool:
    """Each folder and the file named exactly as written (item 179d-4): Windows and macOS find `e.dp` for
    `import self.E`, and the same package then fails on Linux."""
    import os

    here = root
    for name in names:
        try:
            if name not in os.listdir(here):
                return False
        except OSError:
            return False
        here = here / name
    return True


@dataclass(eq=False)
class Package:
    name: str
    root: Path
    source_root: Path
    entry: Path | None
    deps: dict[str, Path] = field(default_factory=dict)
    implicit: bool = False
    provenance: dict = field(default_factory=dict)  # policy name -> {forbid, require, waiver} (spec 7.7)
    targets: dict = field(default_factory=dict)  # target name -> {kind, entry (Path), export, formats, provenance}
    asset_roots: list = field(default_factory=list)  # declared [assets] roots (Paths inside the package)
    limits: dict = field(default_factory=dict)  # [limits]: loop_steps, call_depth, choose_budget (spec 20.4)
    version: str = "0.0.0"
    edition: str = "robotics-1"
    kind: str = "application"  # or "library"
    license: str = ""
    dep_sources: dict = field(default_factory=dict)  # alias -> "path+../x" or "git+URL@commit"
    dep_reqs: dict = field(default_factory=dict)  # alias -> version requirement text, if any
    extension: object = None  # extensions.Extension when the manifest has an [extension] section


@dataclass(eq=False)
class CompUnit:
    """One source file = one root module."""

    key: str  # stable identity, e.g. "arm-project:self.geometry"
    prefix: list[str]  # qualified-name prefix for symbols declared in this file
    source: SourceFile
    module: Module
    package: Package
    scope: object = None  # filled in by the checker (ModuleScope)


@dataclass
class ImportTarget:
    unit: CompUnit
    members: list[str]  # remaining path inside the unit, e.g. ["geometry"] for dep.geometry


@dataclass(eq=False)
class Program:
    entry: CompUnit | None
    units: list[CompUnit]
    imports: dict[int, ImportTarget]  # id(Import node) -> target
    diags: DiagnosticBag
    ext_imports: dict = field(default_factory=dict)  # id(Import node) -> registered extension namespace


def _key_span(src: SourceFile, key: str) -> Span:
    """Best-effort location of a manifest key (tomllib does not report positions)."""
    i = src.text.find(key)
    if i < 0:
        return Span(src, 0, min(1, len(src.text)))
    return Span(src, i, i + len(key))


class Loader:
    def __init__(self) -> None:
        self.diags = DiagnosticBag()
        self.units: dict[Path, CompUnit] = {}
        self.ordered: list[CompUnit] = []
        self.imports: dict[int, ImportTarget] = {}
        self.packages: dict[Path, Package] = {}
        self._state: dict[Path, str] = {}  # visiting | done
        self._stack: list[tuple[CompUnit, Import | None]] = []
        self._version_reported: set[str] = set()
        self.ext_imports: dict[int, str] = {}
        self.plugin_imports: dict[int, str] = {}  # an import of a namespace of a plugin written in Da Ponte: the annotation it needs
        self._ext_owner: dict[str, Path] = {}  # extension namespace -> package root (one per program)

    # -------------------------------------------------------------- manifests

    def find_package(self, start: Path) -> Package:
        for d in [start, *start.parents]:
            if (d / named(d, MANIFEST)).is_file():
                return self.read_manifest(d)
        return Package(start.name or "main", start, start, None, implicit=True)

    def read_manifest(self, root: Path) -> Package:
        root = root.resolve()
        if root in self.packages:
            return self.packages[root]
        path = root / named(root, MANIFEST)
        text = path.read_text(encoding="utf-8")
        src = SourceFile(str(path), text)
        try:
            data = tomllib.loads(text)
        except tomllib.TOMLDecodeError as err:
            self.diags.error("MANIFEST_INVALID", f"{MANIFEST} is not valid TOML: {err}", Span(src, 0, 1))
            data = {}
        for k in data:
            if k not in TOP_KEYS:
                self.diags.error("MANIFEST_INVALID", f"unknown section [{k}] in {MANIFEST}", _key_span(src, k),
                                 help=f"known sections: {', '.join(sorted(TOP_KEYS))}")
        pkg = data.get("package", {})
        for k in pkg:
            if k not in PACKAGE_KEYS:
                self.diags.error("MANIFEST_INVALID", f"unknown field '{k}' in [package]", _key_span(src, k),
                                 help=f"known fields: {', '.join(sorted(PACKAGE_KEYS))}")
        name = pkg.get("name")
        if not name:
            self.diags.error("MANIFEST_INVALID", f"[package] needs a name", _key_span(src, "[package]"))
            name = root.name
        elif not PACKAGE_NAME.match(str(name)):
            self.diags.error("MANIFEST_INVALID", f"package name '{name}' must be lowercase letters, digits, - and _, "
                             "starting with a letter", _key_span(src, "name"))
        if "version" in pkg:
            from . import deps as _dv
            if _dv.parse_version(str(pkg["version"])) is None:
                self.diags.error("MANIFEST_INVALID", f"version '{pkg['version']}' must be MAJOR.MINOR.PATCH, e.g. 0.1.0",
                                 _key_span(src, "version"))
        if pkg.get("kind", "application") not in ("application", "library"):
            self.diags.error("MANIFEST_INVALID", 'kind is "application" or "library"', _key_span(src, "kind"))
        edition = pkg.get("edition", "robotics-1")
        if edition not in SUPPORTED_EDITIONS:
            self.diags.error("MANIFEST_INVALID", f"unsupported edition '{edition}'", _key_span(src, "edition"),
                             help=f"supported: {', '.join(sorted(SUPPORTED_EDITIONS))}")
        source_root = (root / pkg.get("source_root", "src")).resolve()
        entry = (root / pkg["entry"]).resolve() if "entry" in pkg else None
        if entry is not None and not entry.is_file():
            self.diags.error("MANIFEST_INVALID", f"entry file '{pkg['entry']}' does not exist",
                             _key_span(src, "entry"))
        from . import deps as dep_mod

        deps: dict[str, Path] = {}
        sources: dict[str, str] = {}
        reqs: dict[str, str] = {}
        for alias, spec in data.get("dependencies", {}).items():
            if (not isinstance(spec, dict) or set(spec) - {"path", "git", "rev", "version"}
                    or ("path" in spec) == ("git" in spec) or ("rev" in spec and "git" not in spec)):
                self.diags.error(
                    "MANIFEST_INVALID",
                    f'dependency \'{alias}\' is written {alias} = {{ path = "../{alias}" }} or '
                    f'{alias} = {{ git = "URL", rev = "<commit>" }}, optionally with version = "^0.1"',
                    _key_span(src, alias))
                continue
            if alias in ("self", "std"):
                self.diags.error("MANIFEST_INVALID", f"'{alias}' is reserved and cannot name a dependency",
                                 _key_span(src, alias))
                continue
            if "version" in spec:
                if dep_mod.parse_requirement(spec["version"]) is None:
                    self.diags.error("MANIFEST_INVALID", f"dependency '{alias}': '{spec['version']}' is not a version "
                                     'requirement (e.g. "^0.1", "~1.2.3", "=1.0.0", ">=1.0, <2.0")', _key_span(src, alias))
                    continue
                reqs[alias] = spec["version"]
            if "git" in spec:
                rev = str(spec.get("rev", ""))
                if not dep_mod.COMMIT.match(rev):
                    self.diags.error("DEPENDENCY_SOURCE_INVALID",
                                     f"dependency '{alias}': rev must be an exact 40-character commit hash"
                                     + (f", not '{rev}'" if rev else ""), _key_span(src, alias),
                                     notes=["branch and tag names can move, so builds would not be reproducible "
                                            "(spec 12.8)"],
                                     help="find the commit with `git rev-parse <branch>` and write it as rev")
                    continue
                local, err = dep_mod.fetch_git(str(spec["git"]), rev)
                if local is None:
                    self.diags.error("DEPENDENCY_FETCH_FAILED", f"dependency '{alias}': could not fetch "
                                     f"{spec['git']} at {rev[:12]}: {err}", _key_span(src, alias))
                    continue
                deps[alias] = Path(local).resolve()  # one spelling: Windows 8.3 short names (RUNNER~1) expand
                sources[alias] = f"git+{spec['git']}@{rev}"
            else:
                deps[alias] = (root / spec["path"]).resolve()
                sources[alias] = f"path+{spec['path']}"
        package = Package(name, root, source_root, entry, deps)
        package.version = str(pkg.get("version", "0.0.0"))
        package.kind = str(pkg.get("kind", "application"))
        package.license = str(pkg.get("license", ""))
        package.edition = edition
        package.dep_sources = sources
        package.dep_reqs = reqs
        package.provenance = self._provenance_policies(data.get("provenance", {}), src)
        package.targets = self._targets(data.get("targets", {}), package, src)
        package.asset_roots = self._asset_roots(data.get("assets", {}), root, src)
        package.limits = self._limits(data.get("limits", {}), src)
        if "extension" in data:
            from . import extensions

            package.extension = extensions.parse_section(
                data["extension"], name, package.version, root,
                lambda msg, k: self.diags.error("MANIFEST_INVALID", msg, _key_span(src, k)))
        self.packages[root] = package
        return package

    def _targets(self, section, package: "Package", src: SourceFile) -> dict:
        """[targets.NAME] (spec 12.3, 15.4): what to build, from which entry, and which export."""
        out = {}
        if not isinstance(section, dict):
            self.diags.error("MANIFEST_INVALID", "[targets] holds named targets, e.g. [targets.forearm]",
                             _key_span(src, "targets"))
            return out
        for tname, t in section.items():
            where = _key_span(src, f"targets.{tname}")
            problems = []
            if not isinstance(t, dict):
                t, problems = {}, ["must be a table"]
            problems += [f"unknown key '{k}' (known: {', '.join(sorted(TARGET_KEYS))})" for k in t if k not in TARGET_KEYS]
            kind = t.get("kind")
            if kind not in TARGET_KINDS:
                problems.append(f"kind must be one of {', '.join(sorted(TARGET_KINDS))}")
            export = t.get("export")
            if not isinstance(export, str) or not export.strip():
                problems.append('needs export = "module.member", the path from the entry module (its own name '
                                "left out)")
            entry = package.entry
            if "entry" in t:
                entry = (package.root / str(t["entry"])).resolve()
                if not entry.is_file():
                    problems.append(f"entry file '{t['entry']}' does not exist")
                elif package.root not in entry.parents:
                    problems.append(f"entry file '{t['entry']}' is outside the package")
            elif entry is None:
                problems.append("needs entry = \"src/….dp\" (the package declares no entry)")
            formats = t.get("formats")
            if formats is not None:
                if kind != "cad":
                    problems.append("formats only applies to cad targets")
                elif not isinstance(formats, list) or not formats or set(formats) - CAD_FORMATS:
                    problems.append(f"formats is a list of {', '.join(sorted(CAD_FORMATS))}")
            policy = t.get("provenance")
            if policy is not None and policy != "release" and policy not in package.provenance:
                problems.append(f"provenance = \"{policy}\" names no [provenance.{policy}] policy")
            if problems:
                for p in problems:
                    self.diags.error("MANIFEST_INVALID", f"[targets.{tname}]: {p}", where)
                continue
            out[tname] = {"kind": kind, "entry": entry, "export": export, "formats": tuple(formats or ("stl", "step")),
                          "provenance": policy}
        return out

    def _limits(self, section, src: SourceFile) -> dict:
        """[limits] (spec 20.4): evaluation budgets. Running out is reported as an incomplete result."""
        out = {}
        if not isinstance(section, dict):
            self.diags.error("MANIFEST_INVALID", "[limits] holds named limits, e.g. loop_steps = 5000000",
                             _key_span(src, "limits"))
            return out
        for k, v in section.items():
            if k not in LIMIT_KEYS:
                self.diags.error("MANIFEST_INVALID", f"unknown limit '{k}' (known: {', '.join(sorted(LIMIT_KEYS))})",
                                 _key_span(src, k))
                continue
            lo, hi = LIMIT_KEYS[k]
            if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
                self.diags.error("MANIFEST_INVALID", f"{k} must be a whole number from {lo} to {hi:,}", _key_span(src, k))
                continue
            out[k] = v
        return out

    def _asset_roots(self, section, root: Path, src: SourceFile) -> list:
        """[assets] roots = [...]: declared folders inside the package (spec 12.3)."""
        if not section:
            return []
        if not isinstance(section, dict) or set(section) != {"roots"} or not isinstance(section["roots"], list):
            self.diags.error("MANIFEST_INVALID", '[assets] has one key: roots = ["assets", ...]', _key_span(src, "assets"))
            return []
        out = []
        for r in section["roots"]:
            p = (root / str(r)).resolve()
            if not p.is_dir():
                self.diags.error("MANIFEST_INVALID", f"asset root '{r}' is not a folder in this package",
                                 _key_span(src, str(r)))
            elif root not in p.parents and p != root:
                self.diags.error("MANIFEST_INVALID", f"asset root '{r}' is outside the package", _key_span(src, str(r)))
            else:
                out.append(p)
        return out

    def _provenance_policies(self, section, src: SourceFile) -> dict:
        """[provenance.<policy>] tables: forbid = [kinds], [[…require]] values/allowed, [[…waiver]]
        value/allow/reason/expires. Malformed policies are reported and dropped."""
        out = {}
        if not isinstance(section, dict):
            self.diags.error("MANIFEST_INVALID", "[provenance] holds named policies, e.g. [provenance.release]",
                             _key_span(src, "provenance"))
            return out
        for pname, pol in section.items():
            problems = []
            if not isinstance(pol, dict):
                problems.append("must be a table")
                pol = {}
            for k in pol:
                if k not in POLICY_KEYS:
                    problems.append(f"unknown key '{k}' (known: {', '.join(sorted(POLICY_KEYS))})")
            for kind in pol.get("forbid", []):
                if kind not in PROVENANCE_PATTERNS:
                    problems.append(f"unknown provenance kind '{kind}' in forbid")
            for rule in pol.get("require", []):
                if not isinstance(rule, dict) or set(rule) != {"values", "allowed"}:
                    problems.append("each [[require]] has exactly values = [...] and allowed = [...]")
                    continue
                problems += [f"unknown provenance kind '{k}' in allowed" for k in rule["allowed"]
                             if k not in PROVENANCE_PATTERNS]
            for w in pol.get("waiver", []):
                if not isinstance(w, dict) or not {"value", "allow", "reason"} <= set(w) or \
                        set(w) - {"value", "allow", "reason", "expires"}:
                    problems.append("each [[waiver]] has value, allow and reason (and optionally expires)")
                    continue
                if not str(w["reason"]).strip():
                    problems.append(f"the waiver for {w['value']} needs a reason")
                if w["allow"] not in PROVENANCE_PATTERNS:
                    problems.append(f"unknown provenance kind '{w['allow']}' in a waiver")
            if problems:
                for p in problems:
                    self.diags.error("PROVENANCE_POLICY_INVALID", f"[provenance.{pname}]: {p}",
                                     _key_span(src, f"provenance.{pname}"))
                continue
            out[pname] = pol
        return out

    # -------------------------------------------------------------- units

    def _load_unit(self, path: Path, package: Package, prefix: list[str], text: str | None = None,
                   name: str | None = None, via: Import | None = None) -> CompUnit | None:
        state = self._state.get(path)
        if state == "done":
            return self.units.get(path)  # None when it failed to parse (reported once, at its first import)
        if state == "visiting":
            start = next(i for i, (u, _) in enumerate(self._stack) if self.units.get(path) is u)
            names = [Path(u.source.name).name for u, _ in self._stack[start:]] + [path.name]
            assert via is not None
            self.diags.error(
                "PACKAGE_CYCLE",
                "imports form a cycle: " + " → ".join(names),
                via.span,
                notes=["module dependency cycles are rejected in the first edition (spec 5.2)"],
            )
            return None
        if text is None:
            try:
                text = path.read_text(encoding="utf-8")
            except FileNotFoundError:
                return None
        source = SourceFile(name or str(path), text)
        try:
            module = parse_source(source)
        except DaPonteError as err:
            self.diags.add(err.diagnostic)
            self._state[path] = "done"
            return None
        for w in getattr(module, "warnings", []):
            self.diags.add(w)
        key = f"{package.name}:{'.'.join(prefix) or '<entry>'}"
        unit = CompUnit(key, prefix, source, module, package)
        self.units[path] = unit
        self._state[path] = "visiting"
        self._stack.append((unit, via))
        for decl in self._imports(module):
            self._resolve_import(decl, unit)
        self._stack.pop()
        self._state[path] = "done"
        self.ordered.append(unit)
        return unit

    def _imports(self, module: Module):
        for d in module.decls:
            if isinstance(d, Import):
                yield d
            elif isinstance(d, Module):
                yield from self._imports(d)

    def _resolve_import(self, node: Import, unit: CompUnit) -> None:
        head, rest = node.path[0], node.path[1:]
        pkg = unit.package
        if head == "std":
            from . import domains

            # A standard-library module written in Da Ponte (src/daponte/stdlib/<name>.dp), when no Python domain is it
            name = ".".join(rest)
            path = STDLIB.joinpath(*rest[:-1], rest[-1] + ".dp") if rest else None
            if name not in domains.REGISTRY and path is not None and path.is_file():
                target = self._load_unit(path.resolve(), self._std_package(), ["std", *rest], via=node)
                if target is not None:
                    self.imports[id(node)] = ImportTarget(target, [])
            return  # otherwise the checker reports standard-library availability
        if head == "self":
            if not rest:
                self.diags.error("IMPORT_INVALID", "`import self` needs a module path, e.g. self.geometry",
                                 node.span)
                return
            path = pkg.source_root.joinpath(*rest[:-1], rest[-1] + ".dp")
            if not path.is_file() and path.with_name(rest[-1] + ".vey").is_file():
                path = path.with_name(rest[-1] + ".vey")  # a source from when the language was called Veyra
            if not path.is_file() or not _exact_case(pkg.source_root, [*rest[:-1], path.name]):
                self.diags.error(
                    "MODULE_NOT_FOUND", f"no file for 'self.{'.'.join(rest)}'", node.span,
                    notes=[f"looked for {path}"],
                    help="create the file, or check the module path (dots map to folders)",
                )
                return
            prefix = rest if pkg is self._entry_package else [pkg.name, *rest]
            target = self._load_unit(path.resolve(), pkg, prefix, via=node)
            if target is not None:
                self.imports[id(node)] = ImportTarget(target, [])
            return
        if head in pkg.deps:
            dep = self._dependency(pkg.deps[head], node, head, pkg.dep_reqs.get(head))
            if dep is not None and dep.extension is not None and ".".join(rest) in dep.extension.namespaces:
                self._extension_import(dep, node, ".".join(rest))
                return
            if dep is None or dep.entry is None:
                return
            target = self._load_unit(dep.entry, dep, [head], via=node)
            if target is not None:
                self.imports[id(node)] = ImportTarget(target, rest)
            return
        hint = ("add it under [dependencies] in daponte.toml" if not pkg.implicit
                else "create a daponte.toml with a [dependencies] section, or use `import self.<file>`")
        self.diags.error("PACKAGE_UNKNOWN", f"unknown package '{head}'", node.span, help=hint)

    def _dependency(self, root: Path, node: Import, alias: str, req: str | None = None) -> Package | None:
        from . import deps as dep_mod

        if not (root / named(root, MANIFEST)).is_file():
            self.diags.error("PACKAGE_NOT_FOUND", f"dependency '{alias}' has no {MANIFEST} at {root}", node.span)
            return None
        dep = self.read_manifest(root)
        if dep.entry is None and dep.extension is None:
            self.diags.error("MANIFEST_INVALID", f"dependency '{alias}' does not declare an entry file", node.span)
        if req is not None and not dep_mod.satisfies(dep.version, req) and alias not in self._version_reported:
            self._version_reported.add(alias)
            self.diags.error("DEPENDENCY_VERSION_MISMATCH",
                             f"dependency '{alias}' requires version {req}, but {dep.name} at {root} is {dep.version}",
                             node.span, help="point the dependency at a matching copy, or change the requirement")
        return dep

    def _extension_import(self, dep: Package, node: Import, ns: str) -> None:
        """`import <alias>.<namespace>` of an extension package (spec 14): only an activated plugin runs."""
        from . import extensions

        ext = dep.extension
        key = ext.qualified(ns)  # type: ignore[attr-defined]
        owner = self._ext_owner.get(key)
        if owner is not None and owner != dep.root:
            self.diags.error("EXTENSION_CONFLICT", f"two packages named {dep.name} both provide {key}", node.span,
                             notes=[f"{owner}", f"{dep.root}"], help="depend on one of them")
            return
        try:
            extensions.load(ext)  # type: ignore[arg-type]
        except extensions.ExtensionError as err:
            self.diags.error(err.code, str(err), node.span, notes=err.notes, help=err.help)
            return
        self._ext_owner[key] = dep.root
        if ext.in_daponte:  # type: ignore[attr-defined]
            self._daponte_plugin_import(dep, node, ns)
            return
        self.ext_imports[id(node)] = key

    def _daponte_plugin_import(self, dep: Package, node: Import, ns: str) -> None:
        """A namespace of a plugin written in Da Ponte: the module of that name its top module exports, which must carry
        the annotation [extension] gives (any, for "*")."""
        from . import extensions
        from .syntax import Module

        ext = dep.extension
        alias = node.path[0]
        target = self._load_unit(ext.plugin, dep, [alias], via=node)  # type: ignore[attr-defined]
        if target is None:
            return
        decls = target.module.decls
        found = None
        for part in ns.split("."):
            found = next((d for d in decls if isinstance(d, Module) and d.name == part and d.exported), None)
            if found is None:
                break
            decls = found.decls
        bad = None
        if found is None:
            bad = f"its plugin {ext.plugin.name} has no exported module '{ns}'"  # type: ignore[attr-defined]
        elif ext.annotation != "*" and ext.annotation not in [a.name for a in found.annotations]:  # type: ignore[attr-defined]
            bad = f"its module '{ns}' must be @{ext.annotation}, as [extension] says"  # type: ignore[attr-defined]
        if bad is not None:
            self.diags.error("EXTENSION_DESCRIPTOR_INVALID", f"extension {ext.package}: {bad}", node.span,  # type: ignore[attr-defined]
                             help="see spec 14.2 for what an extension descriptor provides")
            return
        extensions.DAPONTE_LOADED[ext.qualified(ns)] = ext  # type: ignore[attr-defined]
        self.imports[id(node)] = ImportTarget(target, ns.split("."))
        self.plugin_imports[id(node)] = ext.annotation  # type: ignore[attr-defined]

    _entry_package: Package | None = None
    _std: Package | None = None

    def _std_package(self) -> Package:
        if self._std is None:
            self._std = Package("std", STDLIB, STDLIB, None, kind="library")
        return self._std


def load_program(path: Path | None, text: str, name: str) -> Program:
    from . import extensions

    extensions.DAPONTE_LOADED.clear()  # the plugins written in Da Ponte this program loads (a build names them)
    loader = Loader()
    base = path.parent.resolve() if path is not None else Path.cwd()
    loader._entry_package = loader.find_package(base)
    if loader._entry_package.implicit:
        loader._entry_package.source_root = base
    key_path = path.resolve() if path is not None else base / "<entry>"
    entry = loader._load_unit(key_path, loader._entry_package, [], text=text, name=name)
    if not loader._entry_package.implicit:
        from . import deps as dep_mod

        used = [p for p in loader.packages.values() if p is not loader._entry_package]
        for name_, problem, dev in dep_mod.verify(loader._entry_package.root, used):
            if not dev:
                loader.diags.error("LOCK_MISMATCH", problem, None,
                                   help="if the change is intended, run `daponte lock` and commit daponte.lock")
    program = Program(entry, loader.ordered, loader.imports, loader.diags, loader.ext_imports)
    program.plugin_imports = loader.plugin_imports  # type: ignore[attr-defined]
    return program
