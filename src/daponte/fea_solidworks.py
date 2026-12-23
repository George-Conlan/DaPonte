"""An FEA result as a SolidWorks assembly (`daponte view ... --solidworks` on an fea.static study or an fea.map).

SolidWorks shows stress plots only through its Simulation add-in, which a student licence may lack, so Da Ponte brings
the plot in as geometry: each studied part's outer surface, split into colour bands by the field (von Mises stress
by default), every band a mesh body coloured as `daponte view` colours it, on one scale for the whole map. Each band
is a part named for its range ("upper_arm 0.28-0.35 MPa"), so the feature tree is the legend; the parts with no
study come in grey. The bands are the solver's own surface mesh cut along the iso-lines between bands (the field
taken as linear along each triangle's edges), so a band's edge is the contour itself, not the mesh's zigzag; a band
of fewer than four triangles joins its neighbour, since SolidWorks' STL import hangs on a one-triangle mesh, and
zero-area triangles are left out, which it can hang on too.

Each band is written as a binary STL (a STEP of the same triangles is about eighty times larger), SolidWorks
imports each as a part and colours it, and an assembly places them all at the origin: they are already in assembly
coordinates. It starts its own hidden SolidWorks and closes it when done, or shares yours when it is running
without touching your documents, as solidworks.convert does.
"""

from __future__ import annotations

import base64
import math
import re
import struct
from pathlib import Path

STOPS = ((0.18, 0.27, 0.62), (0.13, 0.52, 0.86), (0.15, 0.72, 0.62), (0.55, 0.82, 0.30), (0.98, 0.82, 0.20),
         (0.96, 0.45, 0.14), (0.80, 0.10, 0.12))  # the page's ramp, blue to red
GREY = (0.42, 0.44, 0.48)
MIN_TRIANGLES = 4


def ramp(t: float) -> tuple:
    t = min(1.0, max(0.0, t)) * (len(STOPS) - 1)
    i = min(len(STOPS) - 2, int(t))
    f = t - i
    return tuple(a + (b - a) * f for a, b in zip(STOPS[i], STOPS[i + 1]))


def _clip(poly: list, level: float, keep_above: bool) -> list:
    """A polygon of (point, value) corners cut at value = level, the field linear along each edge (Sutherland-
    Hodgman): the part at or above the level, or below it."""
    out = []
    n = len(poly)
    for i in range(n):
        (p, v), (q, w) = poly[i], poly[(i + 1) % n]
        pin = v >= level if keep_above else v < level
        qin = w >= level if keep_above else w < level
        if pin:
            out.append((p, v))
        if pin != qin:
            t = (level - v) / (w - v)
            out.append((tuple(p[k] + t * (q[k] - p[k]) for k in range(3)), level))
    return out


def _area2(tri) -> float:
    p, q, r = tri
    u = [q[k] - p[k] for k in range(3)]
    w = [r[k] - p[k] for k in range(3)]
    return ((u[1] * w[2] - u[2] * w[1]) ** 2 + (u[2] * w[0] - u[0] * w[2]) ** 2 + (u[0] * w[1] - u[1] * w[0]) ** 2)


def bands(entries: list, field: str = "stress", count: int = 10) -> tuple[list, float, str]:
    """[(name, study, matrix)] -> ([(name, band, lo, hi, [triangle as 3 points])], top of the scale, unit): each
    surface triangle cut into the bands it spans, the scale from 0 to the largest node value of all."""
    from .fea_view import _one

    parts = []
    top, unit = 0.0, ""
    for name, study, m in entries:
        one = _one(study, m)
        if field not in one["fields"]:
            raise ValueError(f"the study of {name} has no {field} field (it has: {', '.join(one['fields'])})")
        f = one["fields"][field]
        unit = f["unit"]
        top = max(top, max(f["values"]))
        parts.append((name, one, f["values"]))
    top = top or 1.0
    out = []
    for name, one, vals in parts:
        groups: dict = {}
        tris, xyz = one["tris"], one["xyz"]
        for k in range(0, len(tris), 3):
            corners = [(xyz[i], vals[i]) for i in (tris[k], tris[k + 1], tris[k + 2])]
            lo_b = min(count - 1, int(min(v for _, v in corners) / top * count))
            hi_b = min(count - 1, int(max(v for _, v in corners) / top * count))
            if lo_b == hi_b:
                groups.setdefault(lo_b, []).append(tuple(p for p, _ in corners))
                continue
            for band in range(lo_b, hi_b + 1):  # the part of the triangle in each band, cut along the iso-lines
                poly = corners
                if band > 0:
                    poly = _clip(poly, band * top / count, True)
                if band < count - 1:
                    poly = _clip(poly, (band + 1) * top / count, False)
                for i in range(1, len(poly) - 1):
                    tri = (poly[0][0], poly[i][0], poly[i + 1][0])
                    if _area2(tri) > 1e-12:
                        groups.setdefault(band, []).append(tri)
        # SolidWorks' STL import hangs on a mesh of one triangle: a band of fewer than MIN_TRIANGLES joins the
        # band below it (whose range then reaches up to cover it), or above it when it is the lowest
        keys = sorted(groups)
        merged: list = []  # [lowest band, highest band, triangles]
        for band in keys:
            if merged and len(groups[band]) < MIN_TRIANGLES:
                merged[-1][1] = band
                merged[-1][2] += groups[band]
            elif merged and len(merged[-1][2]) < MIN_TRIANGLES:
                merged[-1][1] = band
                merged[-1][2] += groups[band]
            else:
                merged.append([band, band, list(groups[band])])
        for lo_b, hi_b, tris in merged:
            out.append((name, (lo_b + hi_b) / 2, lo_b * top / count, (hi_b + 1) * top / count, tris))
    return out, top, unit


def write_stl(path: Path, triangles: list) -> None:
    """Binary STL, mm. Zero-area triangles are left out: SolidWorks' STL import can hang on them."""
    triangles = [t for t in triangles if _area2(t) > 1e-12]
    with open(path, "wb") as f:
        f.write(b"daponte fea band".ljust(80, b" ") + struct.pack("<I", len(triangles)))
        for p, q, r in triangles:
            u = [q[i] - p[i] for i in range(3)]
            w = [r[i] - p[i] for i in range(3)]
            n = (u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0])
            ln = (n[0] ** 2 + n[1] ** 2 + n[2] ** 2) ** 0.5 or 1.0
            f.write(struct.pack("<12fH", n[0] / ln, n[1] / ln, n[2] / ln, *p, *q, *r, 0))


def stl_centre(path: Path) -> tuple:
    """The centre of a binary STL's bounding box, mm: SolidWorks' import moves the mesh so this is its origin."""
    data = path.read_bytes()
    n = struct.unpack("<I", data[80:84])[0]
    lo, hi = [float("inf")] * 3, [float("-inf")] * 3
    for k in range(n):
        v = struct.unpack("<9f", data[96 + 50 * k:132 + 50 * k])
        for j in range(9):
            lo[j % 3] = min(lo[j % 3], v[j])
            hi[j % 3] = max(hi[j % 3], v[j])
    return tuple((a + b) / 2 for a, b in zip(lo, hi))


def _context_triangles(part) -> list:
    from .viewer import _mesh

    pos = base64.b64decode(_mesh(part.shape, 0.2, 0.3)[0])
    xs = struct.unpack(f"<{len(pos) // 4}f", pos)
    return [((xs[k], xs[k + 1], xs[k + 2]), (xs[k + 3], xs[k + 4], xs[k + 5]), (xs[k + 6], xs[k + 7], xs[k + 8]))
            for k in range(0, len(xs), 9)]


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9 ._()-]+", "_", name)


def write_bands(out_dir: Path, entries: list, context: list = (), field: str = "stress",
                count: int = 10) -> tuple[list, list]:
    """The STL of each band and of each plain part: [(stl path, rgb)], and the legend lines."""
    groups, top, unit = bands(entries, field, count)
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.stl"):
        old.unlink()
    files, legend = [], [f"{count} bands of {field} from 0 to {top:.4g} {unit}, one scale for every part"]
    for name, band, lo, hi, tris in groups:
        label = _safe(f"{name} {lo:.3g}-{hi:.3g} {unit}".replace("/", " per "))
        path = out_dir / f"{label}.stl"
        write_stl(path, tris)
        files.append((path, ramp((band + 0.5) / count)))
        legend.append(f"{label}: {len(tris)} triangles")
    for iid, part in context:
        path = out_dir / f"{_safe(iid)}.stl"
        write_stl(path, _context_triangles(part))
        files.append((path, GREY))
    return files, legend


def to_solidworks(files: list, asm_path: Path, picture: Path | None = None) -> list:
    """Each STL imported into SolidWorks as a coloured part, all placed at the origin in one assembly; returns the
    files written."""
    from .solidworks import SolidWorksError, _save, available, close_ours, start

    if not available():
        raise SolidWorksError("SolidWorks is not installed here (or pywin32 is missing): the band STLs are written")
    import pythoncom
    import win32com.client
    from win32com.client import VARIANT

    ours = [asm_path.parent] + [stl for stl, _ in files]
    sw, shared = start(pythoncom, win32com, ours)
    written = []
    try:
        nothing = VARIANT(pythoncom.VT_DISPATCH, None)
        parts = []
        for stl, rgb in files:
            err = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
            doc = sw.LoadFile4(str(stl), "r", sw.GetImportFileData(str(stl)) or nothing, err)
            if doc is None:
                raise SolidWorksError(f"SolidWorks could not import {stl.name} (error {err.value})")
            vals = list(doc.MaterialPropertyValues)
            vals[0:3] = list(rgb)
            doc.MaterialPropertyValues = VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, vals)
            target = stl.with_suffix(".SLDPRT")
            _save(doc, target, VARIANT, pythoncom)
            sw.CloseDoc(doc.GetTitle)
            parts.append((target, stl_centre(stl)))
            written.append(target)
        template = sw.GetUserPreferenceStringValue(9)  # swDefaultTemplateAssembly
        asm = sw.NewDocument(template, 0, 0, 0)
        if asm is None:
            raise SolidWorksError("SolidWorks could not start a new assembly (no default assembly template?)")
        for p, (cx, cy, cz) in parts:  # each part's mesh was re-centred on import: put the centre back, in m
            err = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
            sw.OpenDoc6(str(p), 1, 1, "", err, VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0))
            comp = asm.AddComponent5(str(p), 0, "", False, "", cx / 1000, cy / 1000, cz / 1000)
            if comp is None:
                raise SolidWorksError(f"SolidWorks could not place {p.name} in the assembly")
            sw.CloseDoc(Path(p).name)
        # Da Ponte's models are Z-up, SolidWorks' named views Y-up: from the front view, tip Z up (seen from -Y),
        # then turn and tilt to an isometric view from the front, right and above
        asm.ShowNamedView2("*Front", 1)
        view = asm.ActiveView
        view.RotateAboutCenter(-math.pi / 2, 0)
        view.RotateAboutCenter(0, -math.pi / 4)
        view.RotateAboutCenter(math.atan(1 / math.sqrt(2)), 0)
        asm.ViewZoomtofit2()
        asm.ViewDisplayShaded()
        _save(asm, asm_path, VARIANT, pythoncom)
        written.append(asm_path)
        if picture is not None:
            e1 = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
            e2 = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
            if asm.Extension.SaveAs(str(picture), 0, 1, nothing, e1, e2):
                written.append(picture)
        return written
    finally:
        close_ours(sw, shared, ours)
        pythoncom.CoUninitialize()


def entries_of(value) -> tuple[list, list]:
    """(studied entries, context instances) of an fea.map, or one study alone."""
    from .fea_view import IDENTITY

    if hasattr(value, "entries"):
        studied = {iid for iid, _, _ in value.entries}
        return ([(iid, s, m) for iid, m, s in value.entries],
                [(i.id, i.placed) for i in value.assembly.instances if i.id not in studied])
    return [("part", value, IDENTITY)], []


__all__ = ["bands", "write_bands", "write_stl", "to_solidworks", "entries_of", "ramp"]
