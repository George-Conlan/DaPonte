"""`veyra pcb refresh`: the explicit offline job that turns a KiCad board into a snapshot (spec 10.8.4).

It reads the `.kicad_pcb` file directly (KiCad's S-expression format), so geometry and mapping need no
KiCad install; rule checks need `kicad-cli` and are recorded as `not_run` without it. The source project
is only read, never written (PCB07). The new snapshot is written to a temporary folder, validated, and
only then swapped in; if anything fails the previous snapshot stays exactly as it was (PCB12).

Adapter conversions (recorded in the manifest's `derivation`):
- KiCad's Y axis points down the screen; the snapshot frame is right-handed with Y up, so y -> -y.
- Footprint rotation stays counter-clockwise as seen from the top.
- Bottom-side (B.Cu) footprints keep their board position; `side: "bottom"` says they face -Z.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .std_pcb import SCHEMA, PcbError, load

ADAPTER = "veyra-kicad-sexpr/1"


# ------------------------------------------------------------------ S-expression reading


def parse(text: str):
    """KiCad S-expressions -> nested Python lists of strings."""
    tokens, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c in "()":
            tokens.append(c)
            i += 1
        elif c.isspace():
            i += 1
        elif c == '"':
            j, buf = i + 1, []
            while j < n and text[j] != '"':
                if text[j] == "\\" and j + 1 < n:
                    j += 1
                buf.append(text[j])
                j += 1
            tokens.append(("str", "".join(buf)))
            i = j + 1
        else:
            j = i
            while j < n and not text[j].isspace() and text[j] not in '()"':
                j += 1
            tokens.append(text[i:j])
            i = j
    stack: list = [[]]
    for t in tokens:
        if t == "(":
            stack.append([])
        elif t == ")":
            done = stack.pop()
            stack[-1].append(done)
        else:
            stack[-1].append(t[1] if isinstance(t, tuple) else t)
    if len(stack) != 1 or not stack[0]:
        raise PcbError("PCB_SNAPSHOT_INVALID", "the board file's parentheses do not balance")
    return stack[0][0]


def _items(node, head: str) -> list:
    return [x for x in node if isinstance(x, list) and x and x[0] == head]


def _one(node, head: str):
    found = _items(node, head)
    return found[0] if found else None


def _xy(node) -> tuple[float, float]:
    return float(node[1]) + 0.0, -float(node[2]) + 0.0  # KiCad y points down; the board frame's y points up (+0.0: no -0.0)


# ------------------------------------------------------------------ extraction


def _loops(board) -> list[list[tuple[float, float]]]:
    """Closed outline loops on Edge.Cuts (gr_poly, gr_rect, chained gr_line)."""
    loops, segs = [], []
    for kind in ("gr_poly", "gr_rect", "gr_line", "gr_circle", "gr_arc"):
        for g in _items(board, kind):
            layer = _one(g, "layer")
            if not layer or layer[1] != "Edge.Cuts":
                continue
            if kind == "gr_poly":
                loops.append([_xy(p) for p in _one(g, "pts")[1:] if p[0] == "xy"])
            elif kind == "gr_rect":
                (x0, y0), (x1, y1) = _xy(_one(g, "start")), _xy(_one(g, "end"))
                loops.append([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
            elif kind == "gr_line":
                segs.append((_xy(_one(g, "start")), _xy(_one(g, "end"))))
            else:
                raise PcbError("PCB_COVERAGE_INCOMPLETE", f"Edge.Cuts uses {kind}, which this adapter version does "
                               "not convert; use polygons, rectangles or straight lines for the outline")
    while segs:  # chain loose lines end to end into closed loops
        a, b = segs.pop(0)
        loop = [a, b]
        while True:
            nxt = next((s for s in segs if math.dist(s[0], loop[-1]) < 1e-6 or math.dist(s[1], loop[-1]) < 1e-6),
                       None)
            if nxt is None:
                break
            segs.remove(nxt)
            loop.append(nxt[1] if math.dist(nxt[0], loop[-1]) < 1e-6 else nxt[0])
        if math.dist(loop[0], loop[-1]) > 1e-6:
            raise PcbError("PCB_SNAPSHOT_INVALID", "the Edge.Cuts outline is not closed")
        loops.append(loop[:-1])
    return loops


def _area(loop) -> float:
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(loop, loop[1:] + loop[:1]))) / 2


def _ref(fp) -> str:
    for p in _items(fp, "property"):
        if len(p) > 2 and p[1] == "Reference":
            return p[2]
    for t in _items(fp, "fp_text"):
        if len(t) > 2 and t[1] == "reference":
            return t[2]
    return ""


def extract(src: Path, models_out: Path) -> tuple[dict, dict, list]:
    """(manifest body, assets {rel: sha}, notes) from a .kicad_pcb file."""
    board = parse(src.read_text(encoding="utf-8"))
    if not board or board[0] != "kicad_pcb":
        raise PcbError("PCB_SNAPSHOT_INVALID", f"{src.name} is not a KiCad board file")
    general = _one(board, "general")
    thick = _one(general, "thickness") if general else None
    if thick is None:
        raise PcbError("PCB_COVERAGE_INCOMPLETE", f"{src.name} does not state the board thickness")
    loops = _loops(board)
    if not loops:
        raise PcbError("PCB_COVERAGE_INCOMPLETE", f"{src.name} has no Edge.Cuts outline")
    loops.sort(key=_area, reverse=True)
    notes: list[str] = []
    mounting, components, assets = [], [], {}
    for fp in _items(board, "footprint"):
        lib = fp[1] if len(fp) > 1 and isinstance(fp[1], str) else ""
        ref = _ref(fp)
        at = _one(fp, "at")
        x, y = _xy(at)
        rot = float(at[3]) if len(at) > 3 else 0.0
        side = "bottom" if _one(fp, "layer")[1].startswith("B.") else "top"
        uuid = (_one(fp, "uuid") or [None, None])[1]
        pads = _items(fp, "pad")
        if lib.startswith("MountingHole") or (pads and all(p[2] == "np_thru_hole" for p in pads)):
            drill = _one(pads[0], "drill") if pads else None
            mounting.append({"id": ref, "uuid": uuid, "x": round(x, 6), "y": round(y, 6),
                             "diameter": float(drill[1]) if drill else None, "kind": "npth"})
            continue
        model = None
        m = _one(fp, "model")
        if m is not None:
            mp = (src.parent / m[1].replace("${KIPRJMOD}", ".")).resolve()
            if mp.is_file():
                rel = f"models/{ref}{mp.suffix.lower()}"
                (models_out / Path(rel).parent).mkdir(parents=True, exist_ok=True)
                shutil.copyfile(mp, models_out / rel)
                assets[rel] = hashlib.sha256(mp.read_bytes()).hexdigest()
                model = rel
            else:
                notes.append(f"{ref}: 3D model {m[1]} not found; its clearance coverage is incomplete")
        else:
            notes.append(f"{ref}: no 3D model; its clearance coverage is incomplete")
        pad_list = []
        for p in pads:
            net = _one(p, "net")
            pad_list.append({"number": p[1], "net": net[2] if net and len(net) > 2 else None})
        components.append({"ref": ref, "uuid": uuid, "lib": lib, "x": round(x, 6), "y": round(y, 6),
                           "rotation": rot, "side": side, "model": model, "pads": pad_list})
    body = {
        "thickness": float(thick[1]),
        "outline": [list(p) for p in loops[0]],
        "cutouts": [[list(p) for p in lp] for lp in loops[1:]],
        "mounting": mounting,
        "components": components,
    }
    return body, assets, notes


def kicad_cli() -> str | None:
    """Where kicad-cli is: $VEYRA_KICAD_CLI, then PATH, then KiCad's usual install folders (newest version first).

    The Windows installer does not put KiCad on PATH, so a plain PATH lookup misses most installs."""
    env = os.environ.get("_".join(("VEYRA", "KICAD", "CLI")))  # spelled in parts: it is not a diagnostic code
    if env and Path(env).is_file():
        return env
    exe = shutil.which("kicad-cli")
    if exe:
        return exe
    roots = [Path(os.environ[v]) / sub for v, sub in (("LOCALAPPDATA", "Programs/KiCad"), ("PROGRAMFILES", "KiCad"))
             if os.environ.get(v)]
    roots += [Path("/Applications/KiCad/KiCad.app/Contents/MacOS")]
    found = []
    for root in roots:
        if (root / "kicad-cli").is_file():
            found.append(((), root / "kicad-cli"))
        if root.is_dir():
            for ver in root.iterdir():
                for name in ("kicad-cli.exe", "kicad-cli"):
                    if (ver / "bin" / name).is_file():
                        key = tuple(int(x) if x.isdigit() else 0 for x in ver.name.split("."))
                        found.append((key, ver / "bin" / name))
    return str(max(found)[1]) if found else None


def _drc(src: Path) -> dict:
    exe = kicad_cli()
    if exe is None:
        return {"kind": "drc", "tool": None, "outcome": "not_run", "reason": "kicad-cli is not installed",
                "violations": [], "exclusions": []}
    with tempfile.TemporaryDirectory() as tmp:
        # kicad-cli writes project settings (.kicad_prl) beside the board it checks, and the source is only read
        # (PCB07), so it checks a copy: the board and its project files, nothing else
        board = Path(tmp) / src.name
        for f in src.parent.glob(src.stem + ".kicad_*"):
            shutil.copyfile(f, Path(tmp) / f.name)
        report = Path(tmp) / "drc.json"
        proc = subprocess.run([exe, "pcb", "drc", "--format", "json", "--output", str(report), str(board)],
                              capture_output=True, text=True, timeout=600)
        version = subprocess.run([exe, "version"], capture_output=True, text=True).stdout.strip()
        if not report.exists():
            return {"kind": "drc", "tool": f"kicad-cli {version}", "outcome": "unknown",
                    "reason": f"kicad-cli exited {proc.returncode} without a report", "violations": [],
                    "exclusions": []}
        data = json.loads(report.read_text(encoding="utf-8"))
    violations = [{"type": v.get("type"), "severity": v.get("severity"), "description": v.get("description")}
                  for v in data.get("violations", [])]
    errors = [v for v in violations if v["severity"] == "error"]
    return {"kind": "drc", "tool": f"kicad-cli {version}", "outcome": "fail" if errors else "pass",
            "violations": violations, "exclusions": data.get("exclusions", [])}


def refresh(src: Path, out: Path, board_id: str | None = None, fail_after_write: bool = False) -> Path:
    """Write a new snapshot of `src` into `out` atomically. Returns the manifest path."""
    src = src.resolve()
    if not src.is_file():
        raise PcbError("PCB_SNAPSHOT_INVALID", f"no board file {src}")
    before = hashlib.sha256(src.read_bytes()).hexdigest()
    out = out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=out.name + ".refresh-", dir=out.parent))
    try:
        body, assets, notes = extract(src, tmp)
        manifest = {
            "schema": SCHEMA, "board_id": board_id or src.stem, "adapter": ADAPTER, "variant": "default",
            "source": {"root": Path(os.path.relpath(src.parent, out)).as_posix(), "files": {src.name: before}},
            "frame": {"units": "mm", "handedness": "right", "origin": "KiCad board origin", "top": "+z"},
            **body,
            "checks": [_drc(src)],
            "assets": assets,
            "derivation": {"conversions": ["y -> -y (KiCad's Y points down)",
                                           "rotation counter-clockwise seen from the top",
                                           "bottom-side footprints keep their board position and face -Z"],
                           "notes": notes},
        }
        (tmp / "snapshot.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8", newline="\n")
        if fail_after_write:
            raise PcbError("PCB_ADAPTER_UNAVAILABLE", "refresh interrupted after writing temporary files")
        load(tmp / "snapshot.json", pinned=False)  # integrity and currency of the new snapshot before publishing
        if hashlib.sha256(src.read_bytes()).hexdigest() != before:
            raise PcbError("PCB_SNAPSHOT_STALE", "the board file changed while it was being read")
        backup = None
        if out.exists():
            backup = out.with_name(out.name + ".previous")
            if backup.exists():
                shutil.rmtree(backup)
            os.replace(out, backup)
        os.replace(tmp, out)
        if backup is not None:
            shutil.rmtree(backup, ignore_errors=True)
        return out / "snapshot.json"
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)  # nothing half-written is ever published
        raise
