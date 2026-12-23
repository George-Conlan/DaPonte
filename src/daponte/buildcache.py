"""Incremental builds (spec 7.6, 16.2; B12).

Each artifact (a part, robot, CNC job or firmware module) has a cache key computed *before*
anything is evaluated, from:

- the content of every declaration it depends on, transitively (source text, not timestamps),
- the recorded value of any `choose` among them (re-resolving changes a value, not the source),
- the Da Ponte version, the backend (and its library version), and the build settings.

If the key and every output file's hash match the record in <out>/.daponte-cache.json, the artifact
is up to date and is neither evaluated nor written. Otherwise it is rebuilt, and the reasons (which
inputs changed) are reported. An incremental rebuild must produce the same bytes as a clean build;
tests/test_buildcache.py checks that (B12).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

CACHE_FILE = ".daponte-cache.json"
FORMAT = 1


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _decl_hash(sym) -> str:
    node = sym.node
    span = node.span
    text = span.source.text[span.start:span.end]
    return _sha(f"{sym.qualified}\n{text}".encode("utf-8"))[:20]


def backend_id(kind: str) -> str:
    from . import __version__

    if kind == "cad":  # CadQuery's version as installed, read without importing it
        import importlib.metadata

        try:
            return f"cad/cadquery-{importlib.metadata.version('cadquery')}/daponte-{__version__}"
        except importlib.metadata.PackageNotFoundError:  # pragma: no cover - CAD builds need CadQuery anyway
            return f"cad/none/daponte-{__version__}"
    if kind == "manufacturing":  # print jobs depend on the slicer and its version (spec 10.7)
        from .std_print3d import slicer_version
        return f"{kind}/daponte-{__version__}/{slicer_version() or 'no-slicer'}"
    if kind == "platformio":  # the generated code depends on the pinned platform it targets
        from .firmware import PLATFORM
        return f"{kind}/daponte-{__version__}/{PLATFORM}"
    if kind in ("pcb", "schematic"):  # KiCad's version is part of what made (or proved) the files
        from .pcb_refresh import kicad_cli
        import subprocess
        exe = kicad_cli()
        ver = subprocess.run([exe, "version"], capture_output=True, text=True).stdout.strip() if exe else "none"
        return f"{kind}/daponte-{__version__}/kicad-{ver}"
    if kind == "drawing":  # the drawing engine's version: a change to how sheets are laid out redraws them
        from .blueprint import VERSION
        return f"{kind}/daponte-{__version__}/drawing-{VERSION}"
    if kind == "extension":  # the plugin's own code is part of what produced the files (spec 14.3)
        from .extensions import backend_ids
        return f"{kind}/daponte-{__version__}/{backend_ids()}"
    return f"{kind}/daponte-{__version__}"


def inputs_of(ck, roots: list) -> dict[str, str]:
    """Content hash of each declaration the roots depend on (the roots included)."""
    out: dict[str, str] = {}
    seen: set = set()
    stack = list(roots)
    while stack:
        s = stack.pop()
        if s in seen:
            continue
        seen.add(s)
        if getattr(s, "node", None) is None or not hasattr(s.node, "span"):
            continue
        h = _decl_hash(s)
        rec = ck.choices_data.get(s.qualified)
        if rec is not None:  # a choose: its value lives in daponte.choices, not in the source
            h += ":" + _sha(json.dumps(rec.get("value"), sort_keys=True).encode())[:12]
        for f in sorted(getattr(ck, "file_inputs", {}).get(s, ())):  # files it reads count as its input
            try:
                h += ":" + _sha(open(f, "rb").read())[:16]
            except OSError:
                h += ":missing"
        out[s.qualified] = h
        stack.extend(ck.deps.get(s, ()))
    return out


def key(ck, roots: list, kind: str, settings: dict) -> tuple[str, dict]:
    inputs = inputs_of(ck, roots)
    meta = {"format": FORMAT, "backend": backend_id(kind), "settings": settings}
    return _sha(json.dumps({"meta": meta, "inputs": inputs}, sort_keys=True).encode()), inputs


ARTIFACT_TYPES = {"cad": "cad.part", "simulation": "sim.mjcf", "manufacturing": "cnc.program",
                  "firmware": "firmware.cpp", "visualization": "plot.svg",
                  "extension": "extension.backend", "ros": "ros2.package",
                  "ftc": "ftc.opmode", "platformio": "platformio.project", "bom": "bom.list",
                  "pcb": "pcb.kicad", "drawing": "drawing.svg",
                  "schematic": "schematic.kicad"}
SCHEMA_VERSION = 1


def metadata(result, sym, name: str, kind: str, k: str, inputs: dict, files: list, settings: dict,
             policy: dict | None) -> dict:
    """Artifact metadata (spec 16.3). `created` is a provenance field only; it never enters a cache key."""
    import datetime

    from . import __version__
    from . import provenance as pv

    pkg = result.program.entry.package
    node = sym.node
    line, _ = node.name_span.source.line_col(node.name_span.start) if hasattr(node, "name_span") else (0, 0)
    src_name = Path(node.span.source.name)
    try:
        src_rel = src_name.resolve().relative_to(pkg.root).as_posix()
    except (ValueError, OSError):
        src_rel = src_name.as_posix()
    warnings = [{"code": d.code, "message": d.message,
                 "at": f"{Path(d.span.source.name).name}:{d.span.source.line_col(d.span.start)[0]}" if d.span else None}
                for d in result.diags.items if d.severity.name == "WARNING"]
    return {
        "artifact_id": f"{pkg.name}:{name}@{k[:16]}",  # from content, not from time
        "artifact_type": ARTIFACT_TYPES[kind],
        "schema_version": SCHEMA_VERSION,
        "producer": {"daponte": __version__, "backend": backend_id(kind)},
        "source": {"declaration": sym.qualified, "file": src_rel, "line": line},
        "inputs": {"package": {"name": pkg.name}, "declarations": inputs},
        "numeric_profile": "binary64 (IEEE 754 double); Int is signed 64-bit",
        "conventions": {"internal_units": "SI (m, kg, s, rad, K)",
                        "file_units": {"cad": "mm", "simulation": "m, rad", "manufacturing": "mm, mm/min, rpm",
                                       "firmware": "SI, as commented", "visualization": "as labelled on the axes",
                                       "extension": "as the extension backend documents",
                                       "ros": "m, kg, rad (ROS)",
                                       "ftc": "m/s, rad/s, motor power -1..1",
                                       "platformio": "SI in the generated C++, as commented",
                                       "bom": "counts, and prices in the project's currency",
                                       "pcb": "mm, y down in the KiCad file; y up in Gerber",
                                       "drawing": "mm on the sheet; sizes at the stated scale",
                                       "schematic": "mm, y down (KiCad schematic)"}[kind],
                        "frames": "right-handed; x forward, y left, z up unless declared (spec 6.3)"},
        "settings": settings,
        "status": "ok",
        "diagnostics": warnings,
        "content": {Path(f).name: _sha(Path(f).read_bytes()) for f in files},
        "created": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "reproducibility": {"class": "content",
                            "meaning": "the same inputs and toolchain give identical bytes (tested: B12)"},
        "provenance": {"sources": pv.summary(pv.sources_of(result.checker, sym)) or "authored values only",
                       "policy": policy},
    }


class Cache:
    def __init__(self, out: Path, clean: bool = False):
        self.path = out / CACHE_FILE
        self.data: dict = {"format": FORMAT, "artifacts": {}}
        if not clean and self.path.is_file():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if loaded.get("format") == FORMAT:
                    self.data = loaded
            except (ValueError, OSError):
                pass  # an unreadable cache is just a cold cache

    def _outputs_intact(self, rec: dict, out: Path) -> bool:
        for rel, digest in rec.get("outputs", {}).items():
            p = out / rel
            if not p.is_file() or _sha(p.read_bytes()) != digest:
                return False
        return True

    def fresh(self, name: str, k: str) -> bool:
        rec = self.data["artifacts"].get(name)
        return rec is not None and rec["key"] == k and self._outputs_intact(rec, self.path.parent)

    def reasons(self, name: str, inputs: dict) -> list[str]:
        rec = self.data["artifacts"].get(name)
        if rec is None:
            return ["no earlier build"]
        old = rec.get("inputs", {})
        changed = sorted(n for n in set(old) | set(inputs) if old.get(n) != inputs.get(n))
        if changed:
            return [f"{', '.join(changed)} changed"]
        if not self._outputs_intact(rec, self.path.parent):
            return ["output files were missing or edited"]
        return ["the compiler, backend or build settings changed"]

    def record(self, name: str, k: str, inputs: dict, files: list[Path], reasons: str = "",
               source: str = "") -> None:
        out = self.path.parent
        self.data["artifacts"][name] = {
            "key": k, "inputs": inputs, "rebuilt_because": reasons,
            "source": source,  # the entry file checked for this build (local cache only, not metadata)
            "outputs": {Path(f).resolve().relative_to(out.resolve()).as_posix(): _sha(Path(f).read_bytes())
                        for f in files},
        }

    def save(self) -> None:
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        tmp.replace(self.path)
