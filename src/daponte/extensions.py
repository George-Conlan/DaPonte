"""Extension packages: custom domains and backends (spec 14; roadmap item 72).

A package becomes an extension by declaring an [extension] section in its daponte.toml:

    [extension]
    plugin = "plugin/routing.dp"           # host code: the native plugin boundary (14.4)
    namespaces = ["routing"]                # imported as <dependency alias>.routing
    annotation = "mechanics"                # which modules may import it ("*": any module)
    language = ">=0.5, <1.0"                # compatible Da Ponte versions
    effects = ["geometry", "file-output"]   # what its host code does (14.4)
    tests = "tests"                         # conformance tests shipped with it (14.2)

A plugin written in Da Ponte (.dp) is checked and run as Da Ponte by both compilers: its top module exports one module
per namespace, with the annotation [extension] gives, and a namespace lowers its own record types by exporting
`fn lower(value: T, profile: Text) -> Map<Text, Text>` (14.3). A legacy Python plugin (.py), run only by this
compiler, defines DOMAINS ({namespace: object with SIGNATURES, ret_type, call}, the same contract
as a standard domain), optionally TYPES ({"<package>.<Type>": {member: Type}}) and BACKEND (an object with
describe(), validate(value, profile) and lower(value, profile, context); 14.3).

Depending on a package never runs its plugin. It runs only after `daponte extension activate <name>` has
recorded the plugin's SHA-256 in the user's Da Ponte home ($DAPONTE_HOME, default ~/.daponte); a changed plugin
needs activating again. Extension names are qualified by their package, so they cannot replace a standard
domain or another package's names, and unit and annotation names cannot be added at all.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

EFFECTS = {
    "geometry": "creates or transforms geometry",
    "offline-simulation": "runs offline numerical models",
    "file-output": "writes build artifacts",
    "device-access": "talks to physical devices",
}
KEYS = {"plugin", "namespaces", "annotation", "language", "effects", "tests", "description"}


class ExtensionError(Exception):
    def __init__(self, code: str, message: str, help: str | None = None, notes: list | None = None):
        super().__init__(message)
        self.code = code
        self.help = help
        self.notes = notes or []


@dataclass
class Extension:
    package: str
    version: str
    root: Path
    plugin: Path
    namespaces: list
    annotation: str
    language: str
    effects: list
    tests: Path | None
    description: str = ""
    module: object = None  # the loaded plugin
    types: dict = field(default_factory=dict)
    backend: object = None

    def digest(self) -> str:
        return hashlib.sha256(self.plugin.read_bytes()).hexdigest()

    def loaded_digest(self) -> str:
        """The digest of the plugin as it was loaded and run: a build names the code it ran, even if the file has
        changed or gone since."""
        return getattr(self, "_digest", None) or self.digest()

    def qualified(self, ns: str) -> str:
        return f"{self.package}.{ns}"

    @property
    def in_daponte(self) -> bool:
        """A plugin written in Da Ponte: a file whose top module exports one module per namespace, checked and run as
        Da Ponte like any other source (both compilers); a .py plugin is run by the Python compiler only."""
        return self.plugin.suffix == ".dp"


def parse_section(section, package: str, version: str, root: Path, error) -> Extension | None:
    """Validate [extension]; `error(message, key)` reports a MANIFEST_INVALID diagnostic."""
    from . import annotations as ann

    if not isinstance(section, dict):
        error("[extension] must be a table", "extension")
        return None
    ok = True
    for k in section:
        if k not in KEYS:
            error(f"unknown field '{k}' in [extension] (known: {', '.join(sorted(KEYS))})", k)
            ok = False
    for k in ("plugin", "namespaces", "annotation", "language", "effects"):
        if k not in section:
            error(f"[extension] needs '{k}'", "[extension]")
            ok = False
    if not ok:
        return None
    plugin = (root / str(section["plugin"])).resolve()
    if plugin.suffix not in (".dp", ".py") or not plugin.is_file():
        error(f"plugin '{section['plugin']}' must be an existing .dp (or .py) file in the package", "plugin")
        ok = False
    elif root.resolve() not in plugin.parents:
        error("the plugin must be inside the package", "plugin")
        ok = False
    names = section["namespaces"]
    if not (isinstance(names, list) and names and all(isinstance(n, str) for n in names)):
        error('namespaces is a list of names, e.g. ["routing"]', "namespaces")
        ok = False
    else:
        for n in names:
            if not all(p.isidentifier() for p in n.split(".")) or n.split(".")[0] == "std":
                error(f"namespace '{n}' must be dotted identifiers, not under std", "namespaces")
                ok = False
    a = section["annotation"]
    if a != "*" and (a not in ann.CATALOG or ann.CATALOG[a].category != "domain"):
        error(f"annotation '{a}' must be a standard domain annotation (e.g. \"mechanics\") or \"*\"; an extension "
              "cannot add annotations", "annotation")
        ok = False
    from . import deps

    if deps.parse_requirement(str(section["language"])) is None:
        error(f"language '{section['language']}' is not a version requirement, e.g. \">=0.5, <1.0\"", "language")
        ok = False
    eff = section["effects"]
    if not (isinstance(eff, list) and eff and all(e in EFFECTS for e in eff)):
        error(f"effects is a non-empty list drawn from: {', '.join(EFFECTS)}", "effects")
        ok = False
    tests = (root / str(section["tests"])).resolve() if "tests" in section else None
    if not ok:
        return None
    return Extension(package, version, root.resolve(), plugin, list(names), a, str(section["language"]),
                     list(eff), tests, str(section.get("description", "")))


# ------------------------------------------------------------------ activation (spec 14.4)


def home() -> Path:
    if os.environ.get("DAPONTE_HOME"):
        return Path(os.environ["DAPONTE_HOME"])
    # an install from before the rename keeps the libraries it set up, until there is a ~/.daponte
    new, old = Path.home() / ".daponte", Path.home() / ".veyra"
    return old if not new.exists() and old.exists() else new


def _records() -> dict:
    try:
        return json.loads((home() / "extensions.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(rec: dict) -> None:
    h = home()
    h.mkdir(parents=True, exist_ok=True)
    tmp = h / "extensions.json.tmp"
    tmp.write_text(json.dumps(rec, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    tmp.replace(h / "extensions.json")


def status(ext: Extension) -> str:
    rec = _records()
    if ext.digest() in rec:
        return "active"
    if any(v.get("package") == ext.package for v in rec.values()):
        return "changed since it was activated"
    return "not activated"


def activate(ext: Extension) -> None:
    rec = _records()
    rec = {d: v for d, v in rec.items() if v.get("package") != ext.package}  # one active revision per package
    rec[ext.digest()] = {"package": ext.package, "version": ext.version, "plugin": str(ext.plugin),
                         "effects": ext.effects}
    _save(rec)


def deactivate(ext: Extension) -> bool:
    rec = _records()
    kept = {d: v for d, v in rec.items() if v.get("package") != ext.package}
    _save(kept)
    return len(kept) != len(rec)


# ------------------------------------------------------------------ loading and registration

BACKENDS: dict = {}  # opaque type name -> Extension with a backend
DAPONTE_LOADED: dict = {}  # "<package>.<namespace>" of a plugin written in Da Ponte -> its Extension


def daponte_backend(t):
    """The backend of a plugin written in Da Ponte that lowers values of type t: (extension, namespace, lower), or None.
    A namespace module lowers its own record types by exporting `fn lower(value: T, profile: Text) -> Map<Text, Text>`
    (spec 14.3), a map from each file's suffix to its text."""
    from . import typesys as T

    if not isinstance(t, T.RecordType):
        return None
    scope = getattr(t.decl, "scope", None)
    lower = scope.members.get("lower") if scope is not None else None
    if lower is None or lower.kind != "fn" or not lower.exported or len(lower.params) != 2:
        return None
    first = lower.params[0][1]
    if not (isinstance(first, T.RecordType) and first.decl is t.decl):
        return None
    root = scope
    while root.parent is not None:
        root = root.parent
    unit = getattr(root, "unit", None)
    ext = getattr(getattr(unit, "package", None), "extension", None)
    if ext is None or not ext.in_daponte:
        return None
    ns = ".".join(scope.path[len(root.path):])
    if ns not in ext.namespaces:
        return None
    return ext, ns, lower


def lower_daponte(ev, found, value, stem: Path, profile: str = "default") -> list:
    """Lower one value through a plugin written in Da Ponte; every file is written beside the others or none is."""
    from .diagnostics import DaPonteError

    ext, ns, lower = found
    name = f"{ext.package}.{ns}"
    try:
        files = ev._invoke(lower, {lower.params[0][0]: value, lower.params[1][0]: profile}, lower.node)
    except DaPonteError as err:
        raise ExtensionError("EXTENSION_BACKEND_FAILED", f"backend {name} rejected {stem.name}: "
                             f"{err.diagnostic.code}: {err.diagnostic.message}") from None
    pairs = dict(files.entries.values()) if hasattr(files, "entries") else {}
    if not pairs:
        raise ExtensionError("EXTENSION_BACKEND_FAILED", f"backend {name} returned no files")
    return _written(name, pairs, stem)


def load(ext: Extension) -> Extension:
    """Run the plugin (only if activated), check its descriptor and register its domains and types."""
    from . import __version__, deps

    st = status(ext)
    if st != "active":
        raise ExtensionError("EXTENSION_NOT_ACTIVATED",
                             f"extension {ext.package} {ext.version} is {st}, so its plugin was not run",
                             notes=[f"its host code ({ext.plugin.name}) " + "; ".join(EFFECTS[e] for e in ext.effects),
                                    "depending on a package never runs its plugin (spec 14.4)"],
                             help=f"review it, then run: daponte extension activate {ext.package}")
    if not deps.satisfies(__version__, ext.language):
        raise ExtensionError("EXTENSION_INCOMPATIBLE", f"extension {ext.package} needs Da Ponte {ext.language}; this "
                             f"is {__version__}")
    if ext.in_daponte:  # checked and run by the compiler itself: its namespaces are its exported modules
        ext._digest = ext.digest()  # type: ignore[attr-defined]
        return ext
    if ext.module is None or getattr(ext, "_digest", None) != ext.digest():
        name = f"daponte_ext_{ext.package}_{ext.digest()[:12]}".replace("-", "_")
        spec = importlib.util.spec_from_file_location(name, ext.plugin)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(mod)
        except Exception as err:  # noqa: BLE001 - any failure in host code is the plugin's
            raise ExtensionError("EXTENSION_DESCRIPTOR_INVALID", f"extension {ext.package}: its plugin failed to "
                                 f"load: {type(err).__name__}: {err}") from None
        _validate(ext, mod)
        ext.module = mod
        ext._digest = ext.digest()  # type: ignore[attr-defined]
    _register(ext)
    return ext


def _validate(ext: Extension, mod) -> None:
    def bad(msg: str):
        raise ExtensionError("EXTENSION_DESCRIPTOR_INVALID", f"extension {ext.package}: {msg}",
                             help="see spec 14.2 for what an extension descriptor provides")

    domains = getattr(mod, "DOMAINS", None)
    if not isinstance(domains, dict) or set(domains) != set(ext.namespaces):
        bad(f"the plugin's DOMAINS must define exactly the namespaces in daponte.toml ({', '.join(ext.namespaces)})")
    for ns, d in domains.items():
        sigs = getattr(d, "SIGNATURES", None)
        if not isinstance(sigs, dict) or not sigs:
            bad(f"{ns} has no SIGNATURES")
        for fn, params in sigs.items():
            if not (isinstance(params, tuple) and all(isinstance(p, tuple) and len(p) == 3 for p in params)):
                bad(f"{ns}.{fn}: each parameter is (name, kind, required)")
        for hook in ("ret_type", "call"):
            if not callable(getattr(d, hook, None)):
                bad(f"{ns} has no {hook}(...) hook")
    types = getattr(mod, "TYPES", {})
    if not isinstance(types, dict):
        bad("TYPES must map type names to their members")
    for t in types:
        if not t.startswith(ext.package + "."):
            bad(f"type '{t}' must be qualified by the package, e.g. '{ext.package}.{t.split('.')[-1]}'")
    ext.types = dict(types)
    be = getattr(mod, "BACKEND", None)
    if be is not None:
        for hook in ("describe", "validate", "lower"):
            if not callable(getattr(be, hook, None)):
                bad(f"BACKEND has no {hook}(...) (spec 14.3)")
        desc = be.describe()
        if not (isinstance(desc, dict) and desc.get("name") and desc.get("version")
                and set(desc.get("types", ())) <= set(types)):
            bad("BACKEND.describe() must give name, version and the types it lowers (declared in TYPES)")
        ext.backend = be


class _Guarded:
    """An extension namespace whose plugin code may raise anything: its own bugs become EXTENSION_PLUGIN_FAILED,
    naming the plugin, instead of a traceback from the compiler. A Da Ponte error the plugin raises on purpose (a
    diagnostic of its own) passes through unchanged."""

    def __init__(self, ext: Extension, ns: str, domain) -> None:
        self.ext, self.ns, self.domain = ext, ns, domain
        self.SIGNATURES = domain.SIGNATURES

    def __getattr__(self, name: str):  # the rest of the contract (VARIADIC, ...) is the plugin's own
        return getattr(self.domain, name)

    def _blame(self, fn: str, err: Exception) -> str:
        return (f"extension {self.ext.package} {self.ext.version}: its plugin {self.ext.plugin.name} raised "
                f"{type(err).__name__} in {self.ns}.{fn}: {err}")

    _HELP = "the fault is in the plugin, not in this program: tell the package's authors, with this message"

    def ret_type(self, ck, fn, bound, e):
        from . import typesys as T

        try:
            return self.domain.ret_type(ck, fn, bound, e)
        except Exception as err:  # noqa: BLE001 - host code: anything it raises is its own failure
            ck.diags.error("EXTENSION_PLUGIN_FAILED", self._blame(fn, err), e.span, help=self._HELP)
            return T.ERROR

    def call(self, ev, fn, e, env, owner):
        from .diagnostics import DaPonteError
        from .evaluator import DependencyFailed, _fail

        try:
            return self.domain.call(ev, fn, e, env, owner)
        except (DaPonteError, DependencyFailed):
            raise
        except Exception as err:  # noqa: BLE001 - host code: anything it raises is its own failure
            raise _fail("EXTENSION_PLUGIN_FAILED", self._blame(fn, err), e.span, help=self._HELP) from None


def _register(ext: Extension) -> None:
    from . import checker
    from . import domains as D
    from . import typesys as T

    for ns in ext.namespaces:
        key = ext.qualified(ns)
        D.REGISTRY[key] = D.Domain(key, ext.annotation, _Guarded(ext, ns, ext.module.DOMAINS[ns]))  # type: ignore[attr-defined,arg-type]
        checker.STD_MODULES[key] = (ext.annotation, ext.module.DOMAINS[ns].SIGNATURES)  # type: ignore[attr-defined]
    T.OPAQUE_MEMBERS.update(ext.types)
    if ext.backend is not None:
        for t in ext.backend.describe().get("types", ()):
            BACKENDS[t] = ext


# ------------------------------------------------------------------ backends (spec 14.3)


def backend_ids() -> str:
    return ",".join(sorted([f"{e.backend.describe()['name']}-{e.backend.describe()['version']}-{e.loaded_digest()[:12]}"
                            for e in {id(x): x for x in BACKENDS.values()}.values()]
                           + [f"{e.package}-{e.version}-{e.loaded_digest()[:12]}"
                              for e in {id(x): x for x in DAPONTE_LOADED.values()}.values()])) or "none"


def lower(type_name: str, value, stem: Path, profile: dict | None = None) -> list:
    """Validate, then lower one value; every file is written beside the others or none is (14.3)."""
    ext = BACKENDS[type_name]
    be = ext.backend
    profile = profile or {"name": "default"}
    name = be.describe()["name"]
    try:
        problems = list(be.validate(value, profile))
    except Exception as err:  # noqa: BLE001
        raise ExtensionError("EXTENSION_BACKEND_FAILED", f"backend {name} failed while validating: {err}") from None
    if problems:
        raise ExtensionError("EXTENSION_BACKEND_FAILED", f"backend {name} rejected {stem.name}: "
                             + "; ".join(str(p) for p in problems))
    context = {"name": stem.name, "settings": {}, "cancelled": lambda: False, "log": lambda msg: None,
               "content_id": ext.loaded_digest()}
    try:
        files = be.lower(value, profile, context)
    except Exception as err:  # noqa: BLE001
        raise ExtensionError("EXTENSION_BACKEND_FAILED", f"backend {name} failed: {type(err).__name__}: {err}") from None
    if not isinstance(files, dict) or not files:
        raise ExtensionError("EXTENSION_BACKEND_FAILED", f"backend {name} returned no files")
    return _written(name, files, stem)


def _written(name: str, files: dict, stem: Path) -> list:
    out: list = []
    for suffix in files:
        if not isinstance(suffix, str) or "/" in suffix or "\\" in suffix or ".." in suffix:
            raise ExtensionError("EXTENSION_BACKEND_FAILED", f"backend {name} named a file outside the build "
                                 f"folder: {suffix!r}")
    tmps = []
    try:
        for suffix, data in files.items():
            target = stem.with_name(stem.name + suffix)
            tmp = target.with_name(target.name + ".tmp")
            tmp.write_bytes(data.encode("utf-8") if isinstance(data, str) else bytes(data))
            tmps.append((tmp, target))
    except Exception:
        for tmp, _ in tmps:
            tmp.unlink(missing_ok=True)
        raise
    for tmp, target in tmps:
        tmp.replace(target)
        out.append(target)
    return out
