"""Package authoring commands (spec 12.10): daponte init, daponte package check, daponte package pack.

- `init` writes a starter package (manifest, documented entry file, README, .gitignore) into a new
  or empty folder, and never replaces an existing project.
- `package check` validates what the package kind requires. Every source file must check; a
  library needs a license field, a README, at least one export, and a /// doc on each export; an
  application's targets must resolve; a daponte.lock, if present, must match.
- `pack` writes dist/<name>-<version>.zip, a deterministic archive (sorted entries, fixed
  timestamps) of the manifest, lockfile, choices, README/LICENSE, sources and asset roots. It does
  not publish anything.
"""

from __future__ import annotations

import hashlib
import re
import zipfile
from pathlib import Path

from .diagnostics import Diagnostic, Severity
from .source import named, source_files

ZIP_TIME = (1980, 1, 1, 0, 0, 0)  # the earliest zip timestamp: archives do not depend on when they were made


# ------------------------------------------------------------------ init


def init(dest: Path, name: str, library: bool) -> tuple[bool, str]:
    if not re.match(r"^[a-z][a-z0-9_-]*$", name):
        return False, f"'{name}' is not a package name: use lowercase letters, digits, - and _, starting with a letter"
    if dest.exists() and any(dest.iterdir()):
        return False, f"{dest} is not empty; daponte init never replaces an existing project"
    module = name.replace("-", "_")
    entry = "src/lib.dp" if library else "src/main.dp"
    files = {
        "daponte.toml": (f'[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "robotics-1"\n'
                       f'kind = "{"library" if library else "application"}"\nentry = "{entry}"\n'
                       'license = "UNLICENSED"  # choose a license before sharing this package\n'),
        entry: (f"/// {name}: say what this {'library provides' if library else 'project builds'}.\n"
                f"module {module} {{\n"
                + ("    /// An example export; replace it with your own.\n"
                   "    export fn double(x: Length) -> Length = x * 2;\n" if library else
                   "    /// An example value; replace it with your own.\n"
                   "    export const example_length = 100 mm;\n")
                + "}\n"),
        "README.md": (f"# {name}\n\nCheck it: `daponte check {entry}`\n\n"
                      + ("Validate it before sharing: `daponte package check`\n" if library else
                         "Evaluate it: `daponte eval " + entry + "`\n")),
        ".gitignore": "build/\ndist/\n",
    }
    for rel, text in files.items():
        p = dest / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
    return True, f"created {'library' if library else 'application'} package '{name}' in {dest}"


# ------------------------------------------------------------------ check


def check(root: Path) -> tuple[list[Diagnostic], list[str]]:
    """(problems, summary lines) for the package at root."""
    from . import deps
    from . import targets as tg
    from .driver import check_file
    from .loader import Loader

    out: list[Diagnostic] = []
    info: list[str] = []

    def problem(code: str, msg: str, sev=Severity.ERROR, span=None, help=None):
        out.append(Diagnostic(code, sev, msg, span, help=help))

    loader = Loader()
    pkg = loader.read_manifest(root)
    out += list(loader.diags)
    if pkg.entry is None:
        problem("PACKAGE_INCOMPLETE", "[package] declares no entry file", help='add entry = "src/lib.dp"')
        return out, info
    sources = sorted(source_files(pkg.source_root)) if pkg.source_root.is_dir() else []
    entry_result = None
    for f in sources:
        r = check_file(f)
        out += [d for d in r.diags.items if d.severity is Severity.ERROR or f == pkg.entry]
        if f.resolve() == pkg.entry.resolve():
            entry_result = r
    info.append(f"{len(sources)} source file(s) checked")
    if entry_result is None or entry_result.checker is None:
        return out, info
    ck = entry_result.checker
    exports = [s for s in ck.symbols if s.kind in ("const", "fn", "record", "enum") and entry_result.in_entry(s)
               and _public(s)]
    info.append(f"{len(exports)} export(s)")
    if pkg.kind == "library":
        if not pkg.license:
            problem("PACKAGE_INCOMPLETE", "a library needs a license field in [package]",
                    help='add license = "MIT" (or "UNLICENSED" for private use)')
        if not any((root / n).is_file() for n in ("README.md", "README.txt", "README")):
            problem("PACKAGE_INCOMPLETE", "a library needs a README", help="describe what it provides and how to use it")
        if not exports:
            problem("PACKAGE_INCOMPLETE", "a library exports nothing", help="mark its public declarations `export`")
        for s in exports:
            if not getattr(s.node, "doc", ""):
                problem("PACKAGE_UNDOCUMENTED", f"export '{s.qualified}' has no /// doc comment", Severity.WARNING,
                        s.node.name_span, help="say what it is and what units or frames it expects")
    for tname, t in sorted(pkg.targets.items()):
        r = check_file(t["entry"]) if t["entry"] != pkg.entry else entry_result
        if r.checker is None:
            continue
        res, problems = tg.resolve_export(r, tname, t)
        problems = problems or (tg.check_static(res, t) if res is not None else [])
        out += problems
    if pkg.targets:
        info.append(f"{len(pkg.targets)} target(s) resolved")
    from . import testing
    test_files = sorted({f for r in (pkg.source_root, root / "tests") if r.is_dir() for f in source_files(r)})
    ran = 0
    for f in test_files:
        r = check_file(f)
        if r.checker is None or not r.ok:
            continue  # already reported above when it is under the source root
        for o in testing.run(r):
            ran += 1
            if o.status != "pass":
                problem("PACKAGE_INCOMPLETE", f"test {o.name} is {o.status}: {o.message}",
                        help="run `daponte test` for details; unknown is not a pass")
    if ran:
        info.append(f"{ran} test(s) run")
    if (root / named(root, deps.LOCK_FILE)).is_file():
        _, pkgs, _, _ = deps.resolve_all(root)
        for _, msg, dev in deps.verify(root, list(pkgs.values())):
            if not dev:
                problem("LOCK_MISMATCH", msg, help="run `daponte lock` if the change is intended")
        info.append("daponte.lock checked")
    return out, info


def _public(sym) -> bool:
    from .driver import is_public
    return is_public(sym)


# ------------------------------------------------------------------ pack


def pack_files(root: Path) -> list[Path]:
    from .loader import Loader

    pkg = Loader().read_manifest(root)
    files: set[Path] = set()
    for name in ("daponte.toml", "daponte.lock", "daponte.choices", "veyra.toml", "veyra.lock", "veyra.choices", "README.md", "README.txt", "README", "LICENSE",
                 "LICENSE.txt", "LICENSE.md"):
        if (root / name).is_file():
            files.add(root / name)
    if pkg.source_root.is_dir():
        files |= set(source_files(pkg.source_root))
    for a in pkg.asset_roots:
        files |= {p for p in a.rglob("*") if p.is_file()}
    return sorted(files, key=lambda p: p.relative_to(root).as_posix())


def pack(root: Path) -> tuple[Path, str]:
    """Write dist/<name>-<version>.zip deterministically: each file stored (uncompressed), dated 1980-01-01, made on
    system 0 with mode 0o644, as the compiler written in Da Ponte writes it (zip.dp). Returns (path, sha256)."""
    from .loader import Loader

    pkg = Loader().read_manifest(root)
    dist = root / "dist"
    dist.mkdir(exist_ok=True)
    path = dist / f"{pkg.name}-{pkg.version}.zip"
    tmp = path.with_name(path.name + ".tmp")
    prefix = f"{pkg.name}-{pkg.version}/"
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED) as z:
        for f in pack_files(root):
            zi = zipfile.ZipInfo(prefix + f.relative_to(root).as_posix(), date_time=ZIP_TIME)
            zi.external_attr = 0o644 << 16
            zi.create_system = 0
            zi.compress_type = zipfile.ZIP_STORED
            z.writestr(zi, f.read_bytes())
    tmp.replace(path)
    return path, hashlib.sha256(path.read_bytes()).hexdigest()
