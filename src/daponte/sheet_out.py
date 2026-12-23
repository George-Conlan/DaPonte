"""A drawing sheet's DXF and PDF, written by Da Ponte itself (roadmap item 178): the same bytes as the evaluator in
Da Ponte writes them (compiler/src/sheetout.dp), so a blueprint, an assembly drawing or a drawing set is one file
whichever compiler built it.

The DXF is ASCII DXF R12, which every CAD program reads: lines and outlines as polylines of their weight's width,
hidden lines in the HIDDEN line type, centre lines CENTER and cutting planes PHANTOM, filled arrowheads as SOLIDs,
section faces outlined and hatched at 45 degrees (the hatch drawn as lines, as R12 has no hatch), and text with its
alignment (⌀ ± ° as DXF's %%c %%p %%d, any other character beyond ASCII as \\U+XXXX).

The PDF draws each sheet on a page its size, in millimetres: lines with their weights and dashes, filled
arrowheads, section faces hatched within their outlines, and text in DejaVu Sans, its glyphs' outlines from
runtime/daponte_sheet_font.txt as a Type 3 font (with a ToUnicode map, so the text can be searched and copied). Nothing
in either file depends on when or where it was written.
"""

from __future__ import annotations

import math
from pathlib import Path

FONT_FILE = Path(__file__).resolve().parent / "runtime" / "daponte_sheet_font.txt"
STYLES = {"white": ("#ffffff", "#000000"), "blue": ("#1b4a86", "#f4f8ff")}
CHAR = 0.62
HATCH = 1.905  # mm between hatch lines (ANSI31 at 0.6)
PT = 72 / 25.4  # points per mm


def _f4(x: float) -> str:
    return f"{x:.4f}"


def _f3(x: float) -> str:
    return f"{x:.3f}"


def _text_box(x, y, s, size, anchor, rot):
    w, h = len(s) * size * CHAR, size
    if rot:
        if anchor == "middle":
            return (x - h, y - w / 2, x + 0.4, y + w / 2)
        return (x - h, y - w, x + 0.4, y)
    x0 = x - w / 2 if anchor == "middle" else (x - w if anchor == "end" else x)
    return (x0, y - h, x0 + w, y + 0.6)


# ---------------------------------------------------------------- DXF

LTYPES = [("CONTINUOUS", "Solid line", []), ("HIDDEN", "Hidden __ __ __", [1.2, -0.8]),
          ("CENTER", "Center ____ _ ____", [3.0, -0.8, 0.6, -0.8]), ("PHANTOM", "Phantom ____ _ ____", [6.0, -1.5, 1.0, -1.5]),
          ("DASHED", "Dashed __ __", [3.0, -1.5])]


def _ltype(dash) -> str:
    if not dash:
        return ""
    return {"1.2,0.8": "HIDDEN", "3,0.8,0.6,0.8": "CENTER", "6,1.5,1,1.5": "PHANTOM"}.get(dash, "DASHED")


def dxf_words(s: str) -> str:
    out = []
    for c in s.replace("⌀", "%%c").replace("±", "%%p").replace("°", "%%d"):
        out.append(c if ord(c) < 127 else f"\\U+{ord(c):04X}")
    return "".join(out)


def _poly(pts, w, dash, closed, H) -> list:
    lt = _ltype(dash)
    out = ["0", "POLYLINE", "8", "0"] + (["6", lt] if lt else []) + ["66", "1", "10", "0.0000", "20", "0.0000", "70",
                                                                     "1" if closed else "0", "40", _f4(w), "41", _f4(w)]
    for x, y in pts:
        out += ["0", "VERTEX", "8", "0", "10", _f4(x), "20", _f4(H - y)]
    return out + ["0", "SEQEND", "8", "0"]


def hatch_lines(rings) -> list:
    """The 45 degree hatching of rings (sheet mm, y down), even-odd: [(x1, y1, x2, y2)], each line x + y = c."""
    rings = [r for r in rings if len(r) >= 3]
    if not rings:
        return []
    sums = [p[0] + p[1] for r in rings for p in r]
    step = HATCH * math.sqrt(2)
    out = []
    for k in range(math.ceil(min(sums) / step), math.floor(max(sums) / step) + 1):
        c = k * step
        xs = []
        for r in rings:
            n = len(r)
            for i in range(n):
                p, q = r[i], r[(i + 1) % n]
                fp, fq = p[0] + p[1] - c, q[0] + q[1] - c
                if (fp > 0) != (fq > 0):
                    t = fp / (fp - fq)
                    xs.append(p[0] + t * (q[0] - p[0]))
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            out.append((xs[i], c - xs[i], xs[i + 1], c - xs[i + 1]))
    return out


def dxf(sheet) -> str:
    """One sheet as ASCII DXF R12, in mm with y up."""
    W, H = sheet.W, sheet.H
    o = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009", "9", "$INSUNITS", "70", "4",
         "9", "$EXTMIN", "10", "0.0000", "20", "0.0000", "9", "$EXTMAX", "10", _f4(W), "20", _f4(H),
         "9", "$LTSCALE", "40", "1.0000", "0", "ENDSEC",
         "0", "SECTION", "2", "TABLES", "0", "TABLE", "2", "LTYPE", "70", str(len(LTYPES))]
    for name, desc, pattern in LTYPES:
        o += ["0", "LTYPE", "2", name, "70", "0", "3", desc, "72", "65", "73", str(len(pattern)),
              "40", _f4(sum(abs(v) for v in pattern))]
        for v in pattern:
            o += ["49", _f4(v)]
    o += ["0", "ENDTAB", "0", "TABLE", "2", "LAYER", "70", "1", "0", "LAYER", "2", "0", "70", "0", "62", "7",
          "6", "CONTINUOUS", "0", "ENDTAB", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    for it in sheet.items:
        k = it[0]
        if k == "line":
            (x1, y1, x2, y2), w, dash = it[1], it[2], it[3]
            o += _poly([(x1, y1), (x2, y2)], w, dash, False, H)
        elif k == "poly" and len(it[1]) >= 2:
            o += _poly(it[1], it[2], it[3], it[4], H)
        elif k == "stroke" and len(it[1]) >= 2:
            o += _poly(it[1], it[2], None, False, H)
        elif k == "fill":
            pts = it[1]
            for i in range(1, len(pts) - 1):  # a fan of triangles, each a SOLID (its fourth corner its third)
                a, b, c = pts[0], pts[i], pts[i + 1]
                o += ["0", "SOLID", "8", "0", "10", _f4(a[0]), "20", _f4(H - a[1]), "11", _f4(b[0]), "21", _f4(H - b[1]),
                      "12", _f4(c[0]), "22", _f4(H - c[1]), "13", _f4(c[0]), "23", _f4(H - c[1])]
        elif k == "hatch":
            for ring in it[1]:
                if len(ring) >= 3:
                    o += _poly(ring, 0.35, None, True, H)
            for x1, y1, x2, y2 in hatch_lines(it[1]):
                o += ["0", "LINE", "8", "0", "10", _f4(x1), "20", _f4(H - y1), "11", _f4(x2), "21", _f4(H - y2)]
        elif k == "text":
            _, x, y, s, size, anchor, rot, bold, mask = it
            o += ["0", "TEXT", "8", "0", "10", _f4(x), "20", _f4(H - y), "40", _f4(size * 0.72), "1", dxf_words(s)]
            o += (["50", "90.0000"] if rot else []) + ["72", {"start": "0", "middle": "1", "end": "2"}[anchor],
                                                       "11", _f4(x), "21", _f4(H - y), "73", "1"]
    o += ["0", "ENDSEC", "0", "EOF"]
    return "\n".join(o) + "\n"


# ---------------------------------------------------------------- PDF

_FONT = None


def font() -> dict:
    """{("R" or "B", code point): (advance, outline ops)} from runtime/daponte_sheet_font.txt."""
    global _FONT
    if _FONT is None:
        _FONT = {}
        for line in FONT_FILE.read_text(encoding="utf-8").splitlines():
            w = line.split()
            if len(w) < 3 or w[0] not in ("R", "B"):
                continue
            _FONT[(w[0], int(w[1], 16))] = (float(w[2]), w[3:])
    return _FONT


def _rgb(colour: str) -> str:
    return " ".join(_f3(int(colour.lstrip("#")[i:i + 2], 16) / 255) for i in (0, 2, 4))


def _glyph_stream(adv: float, ops: list) -> str:
    out = [f"{_f3(adv)} 0 d0"]
    i = 0
    while i < len(ops):
        op = ops[i]
        if op == "M":
            out.append(f"{ops[i + 1]} {ops[i + 2]} m")
            i += 3
        elif op == "L":
            out.append(f"{ops[i + 1]} {ops[i + 2]} l")
            i += 3
        elif op == "C":
            out.append(" ".join(ops[i + 1:i + 7]) + " c")
            i += 7
        else:
            out.append("h")
            i += 1
    return "\n".join(out + ["f"]) + "\n"


class _Fonts:
    """The glyphs a document uses, a code each (1 to 255) in the order they are first met, per weight."""

    def __init__(self):
        self.codes = {"R": {}, "B": {}}

    def code(self, weight: str, c: int) -> int:
        f = font()
        if (weight, c) not in f:
            c = ord("?")
        got = self.codes[weight]
        if c not in got:
            if len(got) >= 255:
                return got.get(ord("?"), 1)
            got[c] = len(got) + 1
        return got[c]

    def width(self, weight: str, s: str) -> float:
        f = font()
        return sum(f.get((weight, ord(ch)), f[(weight, ord("?"))])[0] for ch in s) / 1000


def _page(sheet, style: str, fonts: _Fonts) -> str:
    paper, ink = STYLES[style]
    W, H = sheet.W, sheet.H
    o = ["q", f"{_f3(PT)} 0 0 {_f3(-PT)} 0 {_f3(H * PT)} cm", f"{_rgb(paper)} rg", f"0 0 {_f3(W)} {_f3(H)} re f",
         f"{_rgb(ink)} RG", f"{_rgb(ink)} rg"]

    def dash(d):
        return "[" + " ".join(d.split(",")) + "] 0 d" if d else "[] 0 d"

    def path(pts, closed):
        return " ".join([f"{_f3(pts[0][0])} {_f3(pts[0][1])} m"] + [f"{_f3(x)} {_f3(y)} l" for x, y in pts[1:]]
                        + (["h"] if closed else []))

    for it in sheet.items:
        k = it[0]
        if k == "line":
            (x1, y1, x2, y2), w, d = it[1], it[2], it[3]
            o.append(f"{_f3(w)} w 0 J 0 j {dash(d)} {path([(x1, y1), (x2, y2)], False)} S")
        elif k == "poly" and len(it[1]) >= 2:
            o.append(f"{_f3(it[2])} w 0 J 1 j {dash(it[3])} {path(it[1], it[4])} S")
        elif k == "stroke" and len(it[1]) >= 2:
            o.append(f"{_rgb(it[3])} RG {_f3(it[2])} w 1 J 1 j [] 0 d {path(it[1], False)} S {_rgb(ink)} RG")
        elif k == "fill" and len(it[1]) >= 3:
            o.append(f"{path(it[1], True)} f")
        elif k == "hatch":
            rings = [r for r in it[1] if len(r) >= 3]
            if rings:
                lines = [f"{_f3(x1)} {_f3(y1)} m {_f3(x2)} {_f3(y2)} l" for x1, y1, x2, y2 in hatch_lines(rings)]
                o.append("q " + " ".join(path(r, True) for r in rings) + " W* n 0.180 w 0 J 0 j [] 0 d "
                         + " ".join(lines) + (" S" if lines else "") + " Q")
                o.append("0.350 w 0 J 1 j [] 0 d " + " ".join(path(r, True) for r in rings) + " S")
        elif k == "text":
            _, x, y, s, size, anchor, rot, bold, mask = it
            if mask:
                b = _text_box(x, y, s, size, anchor, rot)
                o.append(f"{_rgb(paper)} rg {_f3(b[0])} {_f3(b[1])} {_f3(b[2] - b[0])} {_f3(b[3] - b[1])} re f {_rgb(ink)} rg")
            weight = "B" if bold else "R"
            w = fonts.width(weight, s) * size
            shift = {"start": 0.0, "middle": -w / 2, "end": -w}[anchor]
            m = (0.0, -1.0, -1.0, 0.0, x, y + -shift) if rot else (1.0, 0.0, 0.0, -1.0, x + shift, y)
            codes = "".join(f"{fonts.code(weight, ord(ch)):02X}" for ch in s)
            o.append(f"BT /F{1 if weight == 'R' else 2} {_f3(size)} Tf " + " ".join(_f3(v) for v in m)
                     + f" Tm <{codes}> Tj ET")
    o.append("Q")
    return "\n".join(o) + "\n"


def _cmap(codes: dict) -> str:
    pairs = sorted((k, c) for c, k in codes.items())
    lines = ["/CIDInit /ProcSet findresource begin", "12 dict begin", "begincmap",
             "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def", "/CMapName /Da Ponte-UCS def",
             "/CMapType 2 def", "1 begincodespacerange", "<00> <FF>", "endcodespacerange"]
    for i in range(0, len(pairs), 100):
        chunk = pairs[i:i + 100]
        lines.append(f"{len(chunk)} beginbfchar")
        lines += [f"<{k:02X}> <{c:04X}>" for k, c in chunk]
        lines.append("endbfchar")
    lines += ["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"]
    return "\n".join(lines) + "\n"


def pdf(sheets: list, styles: list) -> str:
    """Sheets as the pages of one PDF (ASCII), each in its style."""
    fonts = _Fonts()
    fonts.code("R", ord("?"))
    fonts.code("B", ord("?"))
    contents = [_page(sh, st, fonts) for sh, st in zip(sheets, styles)]
    n = len(sheets)
    objs: dict = {1: "<< /Type /Catalog /Pages 2 0 R >>",
                  2: "<< /Type /Pages /Kids [" + " ".join(f"{5 + 2 * i} 0 R" for i in range(n)) + f"] /Count {n} >>"}
    for i, (sh, c) in enumerate(zip(sheets, contents)):
        objs[5 + 2 * i] = (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_f3(sh.W * PT)} {_f3(sh.H * PT)}] "
                           f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {6 + 2 * i} 0 R >>")
        objs[6 + 2 * i] = f"<< /Length {len(c)} >>\nstream\n{c}endstream"
    nxt = 5 + 2 * n
    f = font()
    for num, weight in ((3, "R"), (4, "B")):
        codes = fonts.codes[weight]
        procs, diffs, widths = [], [], []
        for c, k in sorted(codes.items(), key=lambda t: t[1]):
            adv, ops = f[(weight, c)]
            g = _glyph_stream(adv, ops)
            objs[nxt] = f"<< /Length {len(g)} >>\nstream\n{g}endstream"
            procs.append(f"/g{k} {nxt} 0 R")
            diffs.append(f"/g{k}")
            widths.append(_f3(adv))
            nxt += 1
        cm = _cmap(codes)
        objs[nxt] = f"<< /Length {len(cm)} >>\nstream\n{cm}endstream"
        objs[num] = ("<< /Type /Font /Subtype /Type3 /FontBBox [0 0 0 0] /FontMatrix [0.001 0 0 0.001 0 0] "
                     f"/CharProcs << {' '.join(procs)} >> /Encoding << /Type /Encoding /Differences [1 {' '.join(diffs)}] >> "
                     f"/FirstChar 1 /LastChar {len(codes)} /Widths [{' '.join(widths)}] /Resources << >> "
                     f"/ToUnicode {nxt} 0 R >>")
        nxt += 1
    out = "%PDF-1.4\n"
    offsets = []
    for k in range(1, nxt):
        offsets.append(len(out))
        out += f"{k} 0 obj\n{objs[k]}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {nxt}\n0000000000 65535 f \n" + "".join(f"{x:010d} 00000 n \n" for x in offsets)
    out += f"trailer\n<< /Size {nxt} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    return out
