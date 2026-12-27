"""Dependency versions, git sources and daponte.lock (spec 12.7, 12.8).

Dependencies in daponte.toml:

    robot_math = { path = "../robot_math" }                       # local, editable
    robot_math = { path = "../robot_math", version = "^0.1" }     # ... checked against its manifest
    geo = { git = "https://example.org/geo.git", rev = "<40-hex commit>" }   # exact commit only

`daponte lock` writes daponte.lock: every resolved package's name, version, edition, source, content
digest and dependency edges. Loading verifies locked git packages against their digests; path
dependencies stay editable and are reported as a development resolution.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path

from .source import named

LOCK_FILE = "daponte.lock"
LOCK_VERSION = 1
COMMIT = re.compile(r"^[0-9a-f]{40}$")
_SKIP_DIRS = {"build", ".git", "__pycache__"}


# ------------------------------------------------------------------ versions (Semantic Versioning 2.0 baseline)


def parse_version(text: str) -> tuple[int, int, int] | None:
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:[-+].*)?", str(text).strip())
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def _parse_partial(text: str) -> tuple[int, ...] | None:
    m = re.fullmatch(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?", text.strip())
    if not m:
        return None
    return tuple(int(g) for g in m.groups() if g is not None)


def parse_requirement(text: str):
    """'^1.2', '~1.2.3', '=1.2.3', '>=1.0, <2.0' or bare '1.2' (same as ^1.2). None if malformed."""
    out = []
    for part in str(text).split(","):
        part = part.strip()
        m = re.fullmatch(r"(\^|~|=|>=|<=|>|<)?\s*(.+)", part)
        if not m:
            return None
        op, ver = m[1] or "^", _parse_partial(m[2])
        if ver is None:
            return None
        out.append((op, ver))
    return out or None


def satisfies(version: str, requirement: str) -> bool:
    v = parse_version(version)
    req = parse_requirement(requirement)
    if v is None or req is None:
        return False
    for op, r in req:
        full = r + (0,) * (3 - len(r))
        if op == "=" and v != full:
            return False
        if op in (">=", ">", "<=", "<"):
            ok = {">=": v >= full, ">": v > full, "<=": v <= full, "<": v < full}[op]
            if not ok:
                return False
        if op == "^":
            # ^1.2.3: >=1.2.3 <2.0.0; ^0.2.3: >=0.2.3 <0.3.0; ^0.0.3: =0.0.3 (Cargo-style)
            if v < full:
                return False
            if full[0] > 0 or len(r) == 1:
                if v[0] != full[0]:
                    return False
            elif full[1] > 0 or len(r) == 2:
                if v[:2] != full[:2]:
                    return False
            elif v != full:
                return False
        if op == "~":
            if v < full or v[:min(len(r), 2)] != full[:min(len(r), 2)]:
                return False
    return True


# ------------------------------------------------------------------ git sources


def cache_root() -> Path:
    return Path(os.environ.get("DAPONTE_CACHE") or (Path.home() / ".cache" / "daponte"))


def _rmtree(path: Path) -> None:
    """Remove a folder if it can be (read-only files too, as git writes its objects); one left behind is not an error here."""
    from .std_io import rmtree

    try:
        rmtree(path)
    except OSError:
        pass


def fetch_git(url: str, rev: str) -> tuple[Path | None, str | None]:
    """Check out `url` at exactly commit `rev` into the cache (once). Returns (folder, error)."""
    if shutil.which("git") is None:
        return None, "git is not installed"
    key = hashlib.sha256(url.encode()).hexdigest()[:16]
    dest = cache_root() / "git" / key / rev
    if (dest / ".daponte-checkout").is_file():
        return dest, None
    tmp = dest.with_name(rev + ".partial")
    _rmtree(tmp)
    tmp.parent.mkdir(parents=True, exist_ok=True)
    for cmd in (["git", "clone", "--quiet", "--no-checkout", url, str(tmp)],
                ["git", "-C", str(tmp), "-c", "advice.detachedHead=false", "checkout", "--quiet", rev]):
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            _rmtree(tmp)
            return None, (r.stderr.strip() or r.stdout.strip() or "git failed").splitlines()[-1]
    head = subprocess.run(["git", "-C", str(tmp), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    if head != rev:
        _rmtree(tmp)
        return None, f"checked out {head}, not {rev}"
    (tmp / ".daponte-checkout").write_text(f"{url}\n{rev}\n", encoding="utf-8")
    _rmtree(dest)
    tmp.rename(dest)
    return dest, None


# ------------------------------------------------------------------ content identity and the lockfile


def digest(root: Path) -> str:
    """sha256 over the package's manifest and source files (paths and bytes), independent of timestamps."""
    h = hashlib.sha256()
    files = []
    for p in root.rglob("*"):
        rel = p.relative_to(root)
        if p.is_file() and not (set(rel.parts) & _SKIP_DIRS) and (p.suffix in (".dp", ".vey") or p.name in (
                "daponte.toml", "daponte.choices", "veyra.toml", "veyra.choices")):
            files.append((rel.as_posix(), p))
    for rel, p in sorted(files):
        h.update(rel.encode() + b"\0" + p.read_bytes() + b"\0")
    return "sha256:" + h.hexdigest()


def resolve_all(entry_root: Path):
    """Every package reachable through [dependencies], with the loader's diagnostics."""
    from .loader import Loader

    loader = Loader()
    root_pkg = loader.read_manifest(entry_root)
    seen: dict[Path, object] = {}
    edges: dict[Path, list[tuple[str, Path]]] = {}

    def walk(pkg) -> None:
        edges[pkg.root] = []
        for alias, dep_root in sorted(pkg.deps.items()):
            if not (dep_root / named(dep_root, "daponte.toml")).is_file():
                continue
            dep = loader.read_manifest(dep_root)
            edges[pkg.root].append((alias, dep.root))
            if dep.root not in seen:
                seen[dep.root] = dep
                walk(dep)

    walk(root_pkg)
    return root_pkg, seen, edges, loader.diags


def lock_text(entry_root: Path) -> tuple[str, list]:
    """The daponte.lock content for a package, and any problems resolving it."""
    root_pkg, pkgs, edges, diags = resolve_all(entry_root)
    lines = ["# daponte.lock: written by `daponte lock`. Commit it; do not edit it by hand.",
             f"version = {LOCK_VERSION}", ""]
    for dep_root, pkg in sorted(pkgs.items(), key=lambda kv: (kv[1].name, str(kv[0]))):
        source = _source_of(root_pkg, pkgs, pkg)
        deps = [f"{alias} = {pkgs[r].name}@{pkgs[r].version}" for alias, r in edges.get(dep_root, [])]
        lines += ["[[package]]", f'name = "{pkg.name}"', f'version = "{pkg.version}"', f'edition = "{pkg.edition}"',
                  f'source = "{source}"', f'digest = "{digest(pkg.root)}"',
                  f"development = {'true' if source.startswith('path+') else 'false'}",
                  "dependencies = [" + ", ".join(f'"{d}"' for d in deps) + "]", ""]
    return "\n".join(lines), list(diags)


def _source_of(root_pkg, pkgs: dict, pkg) -> str:
    for owner in [root_pkg, *pkgs.values()]:
        for alias, r in owner.deps.items():
            if Path(r).resolve() == Path(pkg.root).resolve():
                return owner.dep_sources.get(alias, f"path+{r.as_posix()}")
    return f"path+{pkg.root.as_posix()}"


def read_lock(entry_root: Path) -> list[dict] | None:
    import tomllib

    path = entry_root / named(entry_root, LOCK_FILE)
    if not path.is_file():
        return None
    return tomllib.loads(path.read_text(encoding="utf-8")).get("package", [])


def verify(entry_root: Path, loaded_packages: list) -> list[tuple[str, str, bool]]:
    """Compare loaded dependency packages with daponte.lock. Returns (name, problem, is_development)."""
    locked = read_lock(entry_root)
    if locked is None:
        return []
    by_name: dict[str, list[dict]] = {}
    for e in locked:
        by_name.setdefault(e["name"], []).append(e)
    out = []
    for pkg in loaded_packages:
        entries = by_name.get(pkg.name, [])
        match = next((e for e in entries if e.get("version") == pkg.version), None)
        if match is None:
            out.append((pkg.name, f"{pkg.name} {pkg.version} is not in {LOCK_FILE}; run `daponte lock`", False))
            continue
        if match.get("digest") != digest(pkg.root):
            dev = bool(match.get("development"))
            out.append((pkg.name, f"{pkg.name} {pkg.version} changed since {LOCK_FILE} was written"
                                  + (" (a path dependency: development resolution)" if dev else ""), dev))
    return out
