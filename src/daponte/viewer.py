"""`daponte view`: a part or assembly as a 3D page you can turn in any browser, written by Da Ponte from the model itself.

One self-contained HTML file (no downloads, works offline). Each instance of an assembly is its own mesh, drawn
the way CAD tools draw: the model's true edges (from the solid, not guessed from triangles) over smooth-shaded
faces, each part looking like what it is made of (printed plastic, aluminium, steel, a servo's black case, a
belt, a circuit board), lit and shadowed on a floor grid in mm. Click a part for its name, material, mass and
size; standard views, perspective or orthographic, a section plane (the cut faces filled), and an exploded view.
Printed parts show their 0.2 mm layer lines, cast ones a fine grain, brushed metal its streaks, each fading out as
the view zooms away. Shading is physically based (GGX highlights, Fresnel) under a photo studio's lights: a grey sweep, a large soft box,
a strip light and a rim, sharp in polished metal and blurred in matte plastic. Ambient occlusion, in screen space
from the scene's depth and its surfaces' own normals, darkens crevices, inside corners and the gaps between parts
(the Occlusion button, or `#occlusion=off` in the address, turns it off). PNG saves the view at twice the
screen's resolution with a clear background, for documents.
Coordinates are Da Ponte's, in mm, z up.
"""

from __future__ import annotations

import base64
import json
import math
import struct
from html import escape

# what a part looks like, from its material's name: (colour, metal 0..1, roughness 0..1, label)
LOOKS = [
    (("painted red", "red paint"), ("#b3241c", 0.45, 0.42, "red paint")),
    (("champagne",), ("#c8b48f", 0.75, 0.32, "cast aluminium, champagne")),
    (("cast aluminium", "cast aluminum"), ("#b9bcc0", 0.8, 0.4, "cast aluminium")),
    (("rubber", "skin", "silicone"), ("#2c2c2e", 0.0, 0.7, "rubber")),
    (("servo",), ("#26272b", 0.0, 0.4, "black plastic")),
    (("belt", "rubber", "neoprene"), ("#141414", 0.0, 0.85, "rubber")),
    (("green solder",), ("#1d5c34", 0.1, 0.35, "circuit board, green")),  # a board in its solder mask's colour
    (("blue solder",), ("#1b3f86", 0.1, 0.35, "circuit board, blue")),
    (("red solder",), ("#8e1d1d", 0.1, 0.35, "circuit board, red")),
    (("circuit", "pcb", "solder"), ("#17191c", 0.1, 0.4, "circuit board")),
    (("bearing",), ("#c4c8cd", 1.0, 0.25, "bearing steel")),
    (("aluminum", "aluminium", "6061", "7075"), ("#cdd1d6", 1.0, 0.35, "aluminium")),
    (("304", "stainless"), ("#d2d4d8", 1.0, 0.3, "stainless steel")),  # before plain steel: "stainless steel 304"
    (("1018", "steel"), ("#3a3c40", 0.9, 0.4, "black-oxide steel")),
    (("brass", "c360"), ("#c9a64a", 1.0, 0.3, "brass")),
    (("petg", "pla", "abs", "pa12", "pom", "hdpe"), ("#e8762d", 0.0, 0.55, "printed plastic")),
]
DEFAULT_LOOK = ("#9aa3ad", 0.2, 0.5, "")
# the surface a look is drawn with (fine detail in the shader): print layers, casting grain or brushing
TEXTURES = {"printed plastic": 1, "cast aluminium": 2, "cast aluminium, champagne": 2, "cast": 2, "brushed": 3,
            "painted": 4, "red paint": 4}


def texture_of(kind: str) -> int:
    return TEXTURES.get(kind, 0)


def look_of(material):
    """How a part looks: its material's own colour and finish when given, else read from its material's name."""
    colour = getattr(material, "colour", "") or ""
    if colour:
        from .std_material import FINISHES

        metal, rough = FINISHES.get(getattr(material, "finish", "") or "satin")
        return (colour, metal, rough, getattr(material, "finish", "") or "satin")
    return look(getattr(material, "name", "") or "")


def look(material_name: str):
    low = (material_name or "").lower()
    for keys, val in LOOKS:
        if any(k in low for k in keys):
            return val
    return DEFAULT_LOOK


def threads_of(part) -> list:
    """The tapped holes of a part, as the viewer draws them: (axis, a point on it, pitch, drill radius, the thread's
    extent along the axis), from each threaded feature's drill."""
    out = []
    for f in (getattr(part, "features", None) or {}).values():
        th = getattr(f, "thread", None)
        if not th or f.tool is None:
            continue
        ax = tuple(float(c) for c in f.axis)
        bb = f.tool.BoundingBox()
        c = (bb.center.x, bb.center.y, bb.center.z)
        along = [sum((p[i] - c[i]) * ax[i] for i in range(3)) for p in
                 [(x, y, z) for x in (bb.xmin, bb.xmax) for y in (bb.ymin, bb.ymax) for z in (bb.zmin, bb.zmax)]]
        top = max(along) - 1.0  # the drill stands 1 mm proud of the face it enters
        lo = top - th[3] if th[3] is not None else min(along)
        out.append((ax, c, th[1], f.diameter.n * 500.0, (lo, top)))
    return out


def _thread_at(face, threads):
    """The thread a face is the wall of: a cylinder on its axis at its drill's radius."""
    if face.geomType() != "CYLINDER" or not threads:
        return None
    from OCP.BRepAdaptor import BRepAdaptor_Surface

    cyl = BRepAdaptor_Surface(face.wrapped).Cylinder()
    d = cyl.Axis().Direction()
    o = cyl.Axis().Location()
    for t in threads:
        ax, c, pitch, r, _ = t
        if abs(abs(d.X() * ax[0] + d.Y() * ax[1] + d.Z() * ax[2]) - 1) > 1e-6 or abs(cyl.Radius() - r) > 1e-3:
            continue
        w = (o.X() - c[0], o.Y() - c[1], o.Z() - c[2])
        along = sum(w[i] * ax[i] for i in range(3))
        if sum(x * x for x in w) - along * along < 1e-6:
            return t
    return None


SMOOTH = math.cos(math.radians(5.0))  # faces meeting closer to flat than this make a tangent edge, not drawn


def _sharp_edges(s) -> list:
    """The solid's edges that a CAD tool draws with tangent edges removed: where two faces meet at a crease. A seam
    (a face meeting itself, as a cylinder's) and an edge where a fillet runs smoothly into its neighbour are left
    out, so a rounded part reads by its shading, not by a mesh of lines across it."""
    import cadquery as cq
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape

    amap = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(s.wrapped, TopAbs_EDGE, TopAbs_FACE, amap)
    out = []
    for e in s.Edges():
        try:
            faces = list(amap.FindFromKey(e.wrapped))
        except Exception:  # an edge on no face (a wire part): draw it
            out.append(e)
            continue
        distinct = []
        for f in faces:
            if not any(f.IsSame(g) for g in distinct):
                distinct.append(f)
        if len(distinct) < 2:
            if len(faces) >= 2:
                continue  # a seam: the face meets itself
            out.append(e)  # a free edge (an open shell): draw it
            continue
        try:
            mid = e.positionAt(0.5)
            n1 = cq.Face(distinct[0]).normalAt(mid)
            n2 = cq.Face(distinct[1]).normalAt(mid)
            if n1.dot(n2) >= SMOOTH:
                continue  # tangent: the faces run on smoothly
        except Exception:  # a normal the kernel cannot give there: keep the edge
            pass
        out.append(e)
    return out


def _mesh(shape, tolerance: float = 0.02, angular: float = 0.1, threads=()):
    """(positions, normals, edges, ..., thread) as float32 bytes: triangles unindexed; a plane's normal is its own, a
    curved face's normals are the surface's at each vertex (so a loft or fillet shades smooth, as in a CAD tool),
    sharp across faces; edges as line segments along the solid's own edges. `thread` gives each vertex of a tapped
    hole's wall its axis and the helix's phase there (turns of the thread), zero elsewhere, or is empty when the
    part has no tapped hole."""
    s = shape.val() if hasattr(shape, "val") else shape
    # meshed whole, on a copy: faces meshed one at a time split their shared edges differently, leaving pixel-wide
    # cracks along every boundary (seen as dots where the background shows through); one mesh of the solid shares
    # each edge's points between its two faces, so the surface is closed
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepTools import BRepTools

    exact = s
    s = s.copy()
    BRepTools.Clean_s(s.wrapped)  # a mesh made earlier, face by face (a clearance check's), would be reused
    # an absolute deflection (0.02 mm): chords relative to each face's size leave a large curved face so coarse
    # that its triangles crease, and the outline pass marks the creases as dots
    BRepMesh_IncrementalMesh(s.wrapped, tolerance, False, angular, True)
    pos, nor, thr = [], [], []
    for face in s.Faces():
        t = _thread_at(face, threads)
        verts, tris = face.tessellate(tolerance, angular)
        pts = [(v.x, v.y, v.z) for v in verts]
        acc = [[0.0, 0.0, 0.0] for _ in pts]
        for a, b, c in tris:
            pa, pb, pc = pts[a], pts[b], pts[c]
            u = [pb[k] - pa[k] for k in range(3)]
            w = [pc[k] - pa[k] for k in range(3)]
            n = (u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0])
            for i in (a, b, c):
                for k in range(3):
                    acc[i][k] += n[k]
        if face.geomType() != "PLANE":
            for i, v in enumerate(verts):
                try:
                    sn = face.normalAt(v)
                except Exception:  # a degenerate point (a cone's apex): keep the averaged normal
                    continue
                n = acc[i]
                flip = -1.0 if sn.x * n[0] + sn.y * n[1] + sn.z * n[2] < 0 else 1.0
                acc[i] = [flip * sn.x, flip * sn.y, flip * sn.z]
        if t is not None:
            ax, c0, pitch, _, (lo, hi) = t
            u0 = (1.0, 0.0, 0.0) if abs(ax[0]) < 0.9 else (0.0, 1.0, 0.0)
            e1 = (ax[1] * u0[2] - ax[2] * u0[1], ax[2] * u0[0] - ax[0] * u0[2], ax[0] * u0[1] - ax[1] * u0[0])
            e2 = (ax[1] * e1[2] - ax[2] * e1[1], ax[2] * e1[0] - ax[0] * e1[2], ax[0] * e1[1] - ax[1] * e1[0])
        for a, b, c in tris:
            if t is not None:
                # the helix's phase: turns along the axis plus the turn round it, the angle unwrapped within the
                # triangle so no triangle straddles the jump at half a turn
                ph = []
                for i in (a, b, c):
                    w = [pts[i][k] - c0[k] for k in range(3)]
                    along = sum(w[k] * ax[k] for k in range(3))
                    ang = math.atan2(sum(w[k] * e2[k] for k in range(3)), sum(w[k] * e1[k] for k in range(3)))
                    if ph:
                        ang += 2 * math.pi * round((ph[0][1] - ang) / (2 * math.pi))
                    ph.append((along, ang))
            for j, i in enumerate((a, b, c)):
                n = acc[i]
                ln = math.sqrt(n[0] ** 2 + n[1] ** 2 + n[2] ** 2) or 1.0
                pos += pts[i]
                nor += (n[0] / ln, n[1] / ln, n[2] / ln)
                if t is not None:
                    along, ang = ph[j]
                    inside = lo - 1e-6 <= along <= hi + 1e-6
                    thr += (ax[0], ax[1], ax[2], along / pitch + ang / (2 * math.pi)) if inside else (0.0, 0.0, 0.0, 0.0)
                else:
                    thr += (0.0, 0.0, 0.0, 0.0)
    edges = []
    for e in _sharp_edges(s):
        if e.geomType() == "LINE":
            p0, p1 = e.startPoint(), e.endPoint()
            edges += [p0.x, p0.y, p0.z, p1.x, p1.y, p1.z]
            continue
        n = max(12, min(96, int(e.Length() / 1.2)))
        pts = [e.positionAt(k / n) for k in range(n + 1)]
        for p0, p1 in zip(pts, pts[1:]):
            edges += [p0.x, p0.y, p0.z, p1.x, p1.y, p1.z]
    pack = lambda xs: base64.b64encode(struct.pack(f"<{len(xs)}f", *xs)).decode()  # noqa: E731
    bb = exact.BoundingBox()  # the geometry's, not the mesh's
    thread = pack(thr) if threads and any(thr[3::4]) else ""
    return (pack(pos), pack(nor), pack(edges), len(pos) // 9, ((bb.xmin, bb.ymin, bb.zmin), (bb.xmax, bb.ymax, bb.zmax)),
            thread)


def meshes(value) -> list[dict]:
    """One entry per instance of an assembly (in its placed position), or one for a part: its mesh, edges, look,
    material, mass and bounding box."""
    if hasattr(value, "instances"):
        items = [(i.id, i.placed) for i in value.instances]
    else:
        items = [("part", value)]
    out = []
    for name, part in items:
        pos, nor, edges, n, box, thread = _mesh(part.shape, threads=threads_of(part))
        mat = getattr(part, "material", None)
        mname = getattr(mat, "name", "") or ""
        mass = None
        dens = getattr(mat, "density", None)
        if dens is not None:
            from .std_cad import volume_props

            mass = getattr(dens, "n", dens) * volume_props(part.shape.val()).Mass() * 1e-9 * 1000  # g
        colour, metal, rough, kind = look_of(mat)
        out.append({"name": name, "colour": colour, "metal": metal, "rough": rough, "material": mname or "none",
                    "kind": kind, "tex": texture_of(kind), "mass": mass, "pos": pos, "nor": nor, "edges": edges, "triangles": n, "bbox": box,
                    "thread": thread})
    return out


def joints_of(value, parts: list[dict]) -> list[dict]:
    """The assembly's joints for the page: each with the indices of the parts it turns and of its parent."""
    js = getattr(value, "joints", None) or []
    index = {p["name"]: k for k, p in enumerate(parts)}
    names = [j.name for j in js]
    return [{"name": j.name, "at": list(j.at), "axis": list(j.axis), "parts": [index[i] for i in j.parts],
             "parent": names.index(j.parent) if j.parent else -1, "lo": math.degrees(j.lo), "hi": math.degrees(j.hi),
             "slider": j.slider, "ratio": j.ratio} for j in js]


def html(title: str, subtitle: str, parts: list[dict], joints: list | None = None) -> str:
    lo = [min(p["bbox"][0][k] for p in parts) for k in range(3)]
    hi = [max(p["bbox"][1][k] for p in parts) for k in range(3)]
    size = " × ".join(f"{hi[k] - lo[k]:.4g}" for k in range(3)) + " mm"
    total = sum(p["mass"] or 0 for p in parts)
    keep = ("name", "colour", "metal", "rough", "material", "kind", "tex", "mass", "pos", "nor", "edges", "bbox", "thread")
    optional = {"tex": 0, "thread": ""}  # a page made from older parts lists, or from a study's, has neither
    payload = json.dumps({"parts": [{k: p.get(k, optional[k]) if k in optional else p[k] for k in keep} for p in parts],
                          "lo": lo, "hi": hi,
                          "joints": joints or []})
    rows = "".join(
        f'<label class="row" data-i="{k}"><input type="checkbox" checked data-i="{k}"><span class="sw" '
        f'style="background:{p["colour"]}"></span><span class="nm">{escape(p["name"])}</span>'
        f'<span class="ms">{(str(round(p["mass"], 1)) + " g") if p["mass"] else ""}</span></label>'
        for k, p in enumerate(parts))
    tris = sum(p["triangles"] for p in parts)
    return (PAGE.replace("%TITLE%", escape(title)).replace("%SUB%", escape(subtitle))
            .replace("%SIZE%", escape(size)).replace("%ROWS%", rows).replace("%TRIS%", f"{tris:,}")
            .replace("%MASS%", f"{total:,.0f} g" if total else "mass not given")
            .replace("%DATA%", payload))


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>%TITLE%</title>
<style>
:root { --bg: #eef0f3; --panel: #ffffff; --ink: #1d1f23; --muted: #5f6670; --line: #d9dde3; --acc: #2463eb; }
@media (prefers-color-scheme: dark) { :root { --bg: #1b1d21; --panel: #24272c; --ink: #e8eaed; --muted: #9aa1ab;
  --line: #363a41; --acc: #6b9bff; } }
* { box-sizing: border-box; }
html, body { margin: 0; height: 100%; background: var(--bg); color: var(--ink);
  font: 13px/1.45 "Segoe UI", system-ui, Helvetica, Arial, sans-serif; }
#app { display: flex; height: 100%; }
#side { width: 280px; flex: none; background: var(--panel); border-right: 1px solid var(--line); display: flex;
  flex-direction: column; min-height: 0; }
#head { padding: 14px 16px 10px; border-bottom: 1px solid var(--line); }
h1 { font-size: 16px; margin: 0; font-weight: 600; } .sub { color: var(--muted); font-size: 12px; margin-top: 2px; }
#parts { overflow: auto; padding: 6px 8px; flex: 1; }
.row { display: flex; align-items: center; gap: 8px; padding: 5px 8px; border-radius: 6px; cursor: pointer; }
.row:hover { background: var(--bg); } .row.sel { background: color-mix(in srgb, var(--acc) 16%, transparent); }
.sw { width: 12px; height: 12px; border-radius: 3px; flex: none; border: 1px solid rgba(127,127,127,.4); }
.nm { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .ms { color: var(--muted); font-size: 11px; }
#joints { padding: 8px 16px 4px; border-bottom: 1px solid var(--line); }
#joints:empty { display: none; }
.jt { display: grid; grid-template-columns: 1fr auto; gap: 0 8px; align-items: center; margin: 2px 0 6px; }
.jt input { grid-column: 1 / 3; width: 100%; } .jt .v { color: var(--muted); font-size: 11px; }
#info { border-top: 1px solid var(--line); padding: 12px 16px; min-height: 92px; font-size: 12px; }
#info b { font-size: 13px; } #info .k { color: var(--muted); }
#view { flex: 1; position: relative; min-width: 0; background: radial-gradient(ellipse at 50% 35%, #fbfbfc 0%, #e4e7eb 55%, #c9ced5 100%); } canvas { width: 100%; height: 100%; display: block; }
#bar { position: absolute; top: 12px; left: 12px; right: 12px; display: flex; flex-wrap: wrap; gap: 6px; pointer-events: none; }
.grp { display: flex; background: var(--panel); border: 1px solid var(--line); border-radius: 8px; overflow: hidden;
  pointer-events: auto; box-shadow: 0 1px 3px rgba(0,0,0,.08); align-items: center; }
.grp button { border: 0; background: none; color: var(--ink); padding: 6px 10px; font: inherit; cursor: pointer; }
.grp button:hover { background: var(--bg); } .grp button.on { color: var(--acc); font-weight: 600; }
.grp label { padding: 0 8px; color: var(--muted); display: flex; align-items: center; gap: 6px; }
.grp input[type=range] { width: 110px; } .grp select { font: inherit; background: none; color: var(--ink); border: 0; }
#foot { position: absolute; left: 12px; bottom: 10px; color: #5f6670; font-size: 11px; }
#scale { position: absolute; right: 14px; bottom: 10px; color: #5f6670; font-size: 11px; }
@media (max-width: 700px) { #app { flex-direction: column; } #side { width: 100%; max-height: 38%; } }
</style></head><body>
<div id="app"><div id="side"><div id="head"><h1>%TITLE%</h1><div class="sub">%SUB% · %SIZE%</div>
<div class="sub">%MASS% · %TRIS% triangles · drawn by Da Ponte from the model</div></div>
<div id="joints"></div><div id="parts">%ROWS%</div><div id="info"><span class="k">Click a part, here or in the view.</span></div></div>
<div id="view"><canvas id="c"></canvas>
<div id="bar">
 <div class="grp"><button data-v="iso" class="on">Iso</button><button data-v="front">Front</button>
  <button data-v="top">Top</button><button data-v="right">Right</button><button id="fit">Fit</button></div>
 <div class="grp"><button id="proj">Perspective</button><button id="edg" class="on">Edges</button>
  <button id="occ" class="on" title="ambient occlusion: crevices, inside corners and the gaps between parts darken">Occlusion</button>
  <button id="png" title="save this view as a PNG at twice the screen's resolution">PNG</button></div>
 <div class="grp"><label>Section <select id="sax"><option value="">off</option><option value="0">X</option>
  <option value="1">Y</option><option value="2">Z</option></select><input id="sct" type="range" min="0" max="1000" value="500"></label></div>
 <div class="grp"><label>Explode <input id="exp" type="range" min="0" max="1000" value="0"></label></div>
</div>
<div id="foot">drag: orbit · right- or shift-drag: pan · scroll: zoom · click: pick · double-click: fit</div>
<div id="scale">grid 10 mm · z up</div></div></div>
<script>
const D = %DATA%;
const cv = document.getElementById("c");
const gl = cv.getContext("webgl", {antialias: true, stencil: true, alpha: true, premultipliedAlpha: false});
const VS = `attribute vec3 p; attribute vec3 n; attribute vec4 t; uniform mat4 vp; uniform vec3 off; uniform mat4 sh;
uniform mat4 mdl; varying vec3 wp; varying vec3 wn; varying vec4 wt;
void main(){ vec3 q = (mdl * vec4(p, 1.0)).xyz + off; wp = q; wn = mat3(mdl) * n; wt = vec4(mat3(mdl) * t.xyz, t.w);
  gl_Position = vp * sh * vec4(q, 1.0); }`;
const FS = `#extension GL_OES_standard_derivatives : enable
precision highp float; varying vec3 wp; varying vec3 wn; varying vec4 wt;
uniform vec3 col; uniform float metal, rough, hi, mode, alpha, tex; uniform vec3 eye; uniform vec4 clip; uniform vec3 pickc;
vec3 lin(vec3 c){ return pow(c, vec3(2.2)); }
float h3(vec3 p){ p = fract(p * vec3(0.1031, 0.1030, 0.0973)); p += dot(p, p.yzx + 33.33); return fract((p.x + p.y) * p.z); }
float vn(vec3 p){ vec3 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(mix(h3(i), h3(i + vec3(1,0,0)), f.x), mix(h3(i + vec3(0,1,0)), h3(i + vec3(1,1,0)), f.x), f.y),
             mix(mix(h3(i + vec3(0,0,1)), h3(i + vec3(1,0,1)), f.x), mix(h3(i + vec3(0,1,1)), h3(i + vec3(1,1,1)), f.x), f.y), f.z); }
// a surface's fine detail as a slope to tilt the normal by: print layers 0.2 mm apart, casting grain, brushing along x;
// it fades out as a millimetre shrinks to a few pixels, so it never shimmers
vec3 bump(vec3 p, vec3 N, float kind, out float rk){
  float px = length(fwidth(p)); rk = 0.0;
  if (kind < 0.5) return vec3(0.0);
  if (kind < 1.5) { float k = 31.4159, fade = 1.0 - smoothstep(0.025, 0.07, px);
    return vec3(0.0, 0.0, 0.28 * cos(p.z * k)) * fade * (1.0 - abs(N.z)); }
  float e = 0.05;
  if (kind < 2.5) { float fade = 1.0 - smoothstep(0.03, 0.09, px); vec3 g = vec3(0.0);
    for (int o = 0; o < 2; o++) { vec3 q = p * (5.0 + 7.0 * float(o)); float n0 = vn(q);
      g += vec3(vn(q + vec3(e,0,0)) - n0, vn(q + vec3(0,e,0)) - n0, vn(q + vec3(0,0,e)) - n0) / e * (o == 0 ? 0.022 : 0.012);
      if (o == 0) rk = (n0 - 0.5) * 0.2 * fade; }
    return g * fade; }
  // metallic flakes 0.04 mm across, a fine sparkle under the clear coat seen only close up
  if (kind > 3.5) { float fade = 1.0 - smoothstep(0.006, 0.018, px); vec3 i = floor(p * 25.0);
    vec3 f = vec3(h3(i), h3(i + 17.0), h3(i + 41.0)) - 0.5; rk = -0.1 * fade * step(0.85, h3(i + 5.0));
    return f * 0.3 * fade; }
  vec3 q = vec3(p.x * 0.4, p.y * 30.0, p.z * 30.0); float n0 = vn(q), fade = 1.0 - smoothstep(0.02, 0.06, px);
  return vec3(0.0, vn(q + vec3(0,e,0)) - n0, vn(q + vec3(0,0,e)) - n0) / e * 0.06 * fade; }
void main(){
  if (clip.w > -1e8 && dot(wp, clip.xyz) > clip.w) discard;
  if (mode > 2.5) { vec3 Nw = normalize(wn); if (dot(Nw, eye - wp) < 0.0) Nw = -Nw;   // normals, for occlusion
    gl_FragColor = vec4(Nw * 0.5 + 0.5, 1.0); return; }
  if (mode > 1.5) { gl_FragColor = vec4(pickc, 1.0); return; }          // picking
  if (mode > 0.5) { gl_FragColor = vec4(pickc, alpha); return; } // shadow (black) / edges (their colour)
  vec3 base = lin(col);
  if (!gl_FrontFacing) { gl_FragColor = vec4(pow(base * 0.55 + 0.08, vec3(1.0/2.2)), 1.0); return; } // section cap
  vec3 N = normalize(wn), V = normalize(eye - wp);
  if (dot(N, V) < 0.0) N = -N;
  vec3 Nc = N;  // the clear coat's normal: smooth over the flakes under it
  float rk; vec3 g = bump(wp, N, tex, rk); N = normalize(N - (g - dot(g, N) * N)); float rough = clamp(rough + rk, 0.05, 1.0);
  // a tapped hole's thread: the helix's ridges tilt the wall's normal along the axis, fading as a turn shrinks to a
  // few pixels, as a CAD tool's cosmetic thread
  if (dot(wt.xyz, wt.xyz) > 0.25) { float fw = fwidth(wt.w), fade = 1.0 - smoothstep(0.15, 0.35, fw);
    // a 60 degree V: each flank tilts the normal by tan(30 deg) along the axis, turning over sharply at crest
    // and root
    float fl = clamp(sin(6.2832 * wt.w) * 5.0, -1.0, 1.0);
    vec3 ax = normalize(wt.xyz); N = normalize(N + ax * 0.577 * fl * fade); }
  vec3 L1 = normalize(vec3(0.45, -0.35, 0.82)), L2 = normalize(vec3(-0.6, 0.5, 0.35)), L3 = normalize(vec3(0.0, 0.8, -0.2));
  float sky = 0.5 + 0.5 * N.z;
  vec3 amb = mix(vec3(0.22, 0.21, 0.20), vec3(0.62, 0.66, 0.72), sky);
  vec3 diff = base * (1.0 - metal);
  vec3 spec0 = mix(vec3(0.04), base, metal);
  float a = max(rough * rough, 0.02), a2 = a * a, NV = max(dot(N, V), 1e-3), kk = (rough + 1.0) * (rough + 1.0) / 8.0;
  vec3 c = diff * amb * 0.75;
  vec3 Ls[3]; Ls[0] = L1; Ls[1] = L2; Ls[2] = L3; float I[3]; I[0] = 1.7; I[1] = 0.55; I[2] = 0.3;
  for (int k = 0; k < 3; k++) { vec3 L = Ls[k]; float NL = max(dot(N, L), 0.0); vec3 H = normalize(L + V);
    float NH = max(dot(N, H), 0.0), dd = NH * NH * (a2 - 1.0) + 1.0, Dg = a2 / (3.14159 * dd * dd);  // GGX
    float Gs = NL / (NL * (1.0 - kk) + kk) * NV / (NV * (1.0 - kk) + kk);                     // Smith-Schlick
    vec3 F = spec0 + (1.0 - spec0) * pow(1.0 - max(dot(H, V), 0.0), 5.0);
    c += I[k] * NL * (diff * (1.0 - F) * 0.85 + Dg * Gs * F / max(4.0 * NL * NV, 1e-3) * 0.25); }
  // a photo studio: a grey sweep, a large soft box overhead and in front, a strip light to the left, a rim behind;
  // rougher finishes see them blurred
  vec3 R = reflect(-V, N); float bl = 0.06 + rough * 0.55;
  vec3 envc = mix(vec3(0.11, 0.11, 0.12), vec3(0.85, 0.88, 0.92), smoothstep(-0.12 - bl, 0.18 + bl, R.z));
  envc += vec3(2.4) * (1.0 - smoothstep(0.30, 0.30 + bl, distance(R, normalize(vec3(0.35, -0.55, 0.76)))));
  envc += vec3(1.3) * (1.0 - smoothstep(0.12, 0.12 + bl, distance(normalize(R.xy + vec2(1e-4)), normalize(vec2(-0.95, 0.3)))))
                    * smoothstep(-0.2, 0.1, R.z) * (1.0 - smoothstep(0.6, 0.8, R.z));
  envc += vec3(0.9) * (1.0 - smoothstep(0.25, 0.25 + bl, distance(R, normalize(vec3(-0.2, 0.9, 0.4)))));
  envc *= 1.0 - rough * 0.45;
  vec3 F0 = spec0 + (1.0 - spec0) * pow(1.0 - NV, 5.0);
  c += envc * F0 * (1.0 - rough * 0.6) * (0.55 + metal * 0.85);
  // painted metal: a glossy clear coat over the flaked colour, its own sharp reflection of the studio and highlight
  if (tex > 3.5) { vec3 Rc = reflect(-V, Nc); float NVc = max(dot(Nc, V), 1e-3), Fc = 0.04 + 0.96 * pow(1.0 - NVc, 5.0);
    vec3 ec = mix(vec3(0.11, 0.11, 0.12), vec3(0.85, 0.88, 0.92), smoothstep(-0.14, 0.2, Rc.z));
    ec += vec3(2.4) * (1.0 - smoothstep(0.30, 0.33, distance(Rc, normalize(vec3(0.35, -0.55, 0.76)))));
    ec += vec3(1.3) * (1.0 - smoothstep(0.12, 0.15, distance(normalize(Rc.xy + vec2(1e-4)), normalize(vec2(-0.95, 0.3)))))
                    * smoothstep(-0.2, 0.1, Rc.z) * (1.0 - smoothstep(0.6, 0.8, Rc.z));
    float hc = pow(max(dot(Nc, normalize(L1 + V)), 0.0), 900.0) * 6.0;
    c = c * (1.0 - Fc) + (ec + hc) * Fc; }
  c *= 0.9; c = (c * (2.51 * c + 0.03)) / (c * (2.43 * c + 0.59) + 0.14);  // ACES filmic
  c = mix(c, lin(vec3(0.35, 0.55, 1.0)), hi * 0.35);
  gl_FragColor = vec4(pow(c, vec3(1.0/2.2)), 1.0); }`;
const GVS = `attribute vec3 p; uniform mat4 vp; varying vec3 wp; void main(){ wp = p; gl_Position = vp * vec4(p, 1.0); }`;
const GFS = `precision highp float; varying vec3 wp; uniform vec3 ctr; uniform float rad, dark;
void main(){ vec2 g = wp.xy; float d = length(g - ctr.xy) / (rad * 2.2);
  vec2 f1 = abs(fract(g / 10.0 - 0.5) - 0.5) / fwidth(g / 10.0); float l1 = 1.0 - min(min(f1.x, f1.y), 1.0);
  vec2 f2 = abs(fract(g / 50.0 - 0.5) - 0.5) / fwidth(g / 50.0); float l2 = 1.0 - min(min(f2.x, f2.y), 1.0);
  float a = (l1 * 0.10 + l2 * 0.22) * (1.0 - smoothstep(0.35, 1.0, d));
  gl_FragColor = vec4(vec3(dark), a); }`;
function prog(vs, fs){ const p = gl.createProgram();
  for (const [t, s] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) { const x = gl.createShader(t);
    gl.shaderSource(x, s); gl.compileShader(x); if (!gl.getShaderParameter(x, gl.COMPILE_STATUS)) console.error(gl.getShaderInfoLog(x));
    gl.attachShader(p, x); }
  gl.linkProgram(p); return p; }
gl.getExtension("OES_standard_derivatives");
const P = prog(VS, FS), G = prog(GVS, "#extension GL_OES_standard_derivatives : enable\n" + GFS);
// ambient occlusion, in screen space: the scene's depth, then how much of each visible point's hemisphere the
// surfaces near it hide (16 samples, half resolution), blurred and multiplied in under the edges, so crevices,
// inside corners and the gaps between parts darken as a studio's soft light reaches them less
const DT = gl.getExtension("WEBGL_depth_texture");
const QVS = `attribute vec2 q; varying vec2 uv; void main(){ uv = q * 0.5 + 0.5; gl_Position = vec4(q, 0.0, 1.0); }`;
const AOFS = `precision highp float; varying vec2 uv; uniform sampler2D dep, nrm; uniform vec2 px; uniform mat3 rot;
uniform float nr, fr, persp, tn, asp, R; uniform vec3 K[16];
float vz(vec2 t){ float d = texture2D(dep, t).r;   // distance in front of the eye
  if (persp > 0.5) { float z = d * 2.0 - 1.0; return 2.0 * nr * fr / (fr + nr - z * (fr - nr)); } return nr + d * (fr - nr); }
vec3 vpos(vec2 t){ float z = vz(t); vec2 c = t * 2.0 - 1.0; float s = persp > 0.5 ? z * tn : tn;
  return vec3(c.x * s * asp, c.y * s, -z); }
void main(){
  if (texture2D(dep, uv).r >= 1.0) { gl_FragColor = vec4(1.0); return; }   // background
  vec3 P = vpos(uv);
  vec3 N = normalize(rot * (texture2D(nrm, uv).xyz * 2.0 - 1.0));   // the surface's own normal, turned to the eye's axes
  if (dot(N, P) > 0.0) N = -N;
  vec2 fc = mod(floor(gl_FragCoord.xy), 4.0);   // a 4 x 4 tile of turns, which the 4 x 4 blur averages out
  float a = 6.2832 * (fc.x * 4.0 + fc.y + 0.5) / 16.0;
  vec3 r = vec3(cos(a), sin(a), 0.3), T = normalize(r - N * dot(r, N)), B = cross(N, T);
  float occ = 0.0;
  for (int i = 0; i < 16; i++) {
    vec3 S = P + (T * K[i].x + B * K[i].y + N * K[i].z) * R;
    vec2 c = persp > 0.5 ? S.xy / (-S.z * tn * vec2(asp, 1.0)) : S.xy / (tn * vec2(asp, 1.0));
    vec2 t = c * 0.5 + 0.5;
    if (t.x < 0.0 || t.y < 0.0 || t.x > 1.0 || t.y > 1.0) continue;
    float sz = vz(t);
    float near_enough = smoothstep(0.0, 1.0, R / max(abs(-P.z - sz), 1e-4));   // a far wall behind does not count
    float bias = R * 0.04 + sz * 0.0015;   // the depth buffer's own resolution, which coarsens with distance
    occ += (sz < -S.z - bias ? 1.0 : 0.0) * near_enough; }
  gl_FragColor = vec4(vec3(1.0 - occ / 16.0), 1.0); }`;
const CFS = `precision highp float; varying vec2 uv; uniform sampler2D ao; uniform vec2 px; uniform float k;
void main(){ float s = 0.0;
  for (int i = -2; i < 2; i++) for (int j = -2; j < 2; j++) s += texture2D(ao, uv + (vec2(float(i), float(j)) + 0.5) * px).r;
  gl_FragColor = vec4(vec3(mix(1.0, s / 16.0, k)), 1.0); }`;
// a silhouette pixel is the near side of a step in depth: its depth's second difference across it, beyond what the
// surface's own slope explains, so a slanted face never outlines itself
const SFS = `precision highp float; varying vec2 uv; uniform sampler2D dep; uniform vec2 px; uniform float nr, fr, persp;
float vz(vec2 t){ float d = texture2D(dep, t).r;
  if (persp > 0.5) { float z = d * 2.0 - 1.0; return 2.0 * nr * fr / (fr + nr - z * (fr - nr)); } return nr + d * (fr - nr); }
void main(){ float z = vz(uv); if (texture2D(dep, uv).r >= 1.0) discard;
  float sx = vz(uv + vec2(px.x, 0.0)) + vz(uv - vec2(px.x, 0.0)) - 2.0 * z;
  float sy = vz(uv + vec2(0.0, px.y)) + vz(uv - vec2(0.0, px.y)) - 2.0 * z;
  float t = z * 0.004, e = smoothstep(t, 3.0 * t, max(sx, sy));
  if (e <= 0.0) discard;
  gl_FragColor = vec4(0.05, 0.05, 0.06, 0.6 * e); }`;
const AOP = DT ? prog(QVS, AOFS) : null, CP = DT ? prog(QVS, CFS) : null, SP = DT ? prog(QVS, SFS) : null;
const KER = new Float32Array(48);   // 16 directions in the hemisphere, more of them close in
for (let i = 0; i < 16; i++) { const t = i * 2.39996, z = 0.15 + 0.85 * (((i * 7) % 16) + 0.5) / 16, r = Math.sqrt(1 - z * z),
  s = 0.2 + 0.8 * ((i + 1) / 16) ** 2; KER.set([Math.cos(t) * r * s, Math.sin(t) * r * s, z * s], i * 3); }
let occl = !!DT, aoT = null, quad = null;
function aoTargets(w, h){
  if (aoT && aoT.w === w && aoT.h === h) return aoT;
  if (aoT) { [aoT.td, aoT.tc, aoT.ta].forEach(t => gl.deleteTexture(t)); [aoT.fd, aoT.fa].forEach(f => gl.deleteFramebuffer(f)); }
  const tex = (W, H, fmt, type) => { const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t);
    gl.texImage2D(gl.TEXTURE_2D, 0, fmt, W, H, 0, fmt, type, null);
    for (const [p, v] of [[gl.TEXTURE_MIN_FILTER, gl.NEAREST], [gl.TEXTURE_MAG_FILTER, gl.NEAREST],
                          [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, p, v);
    return t; };
  const fbo = (...att) => { const f = gl.createFramebuffer(); gl.bindFramebuffer(gl.FRAMEBUFFER, f);
    att.forEach(([where, t]) => gl.framebufferTexture2D(gl.FRAMEBUFFER, where, gl.TEXTURE_2D, t, 0));
    const ok = gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE; return [f, ok]; };
  const W = Math.max(1, w >> 1), H = Math.max(1, h >> 1);
  const td = tex(w, h, gl.DEPTH_COMPONENT, gl.UNSIGNED_INT), tc = tex(w, h, gl.RGBA, gl.UNSIGNED_BYTE), ta = tex(W, H, gl.RGBA, gl.UNSIGNED_BYTE);
  const [fd, ok1] = fbo([gl.COLOR_ATTACHMENT0, tc], [gl.DEPTH_ATTACHMENT, td]), [fa, ok2] = fbo([gl.COLOR_ATTACHMENT0, ta]);
  gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  if (!quad) quad = buf(new Float32Array([-1, -1, 1, -1, 1, 1, -1, -1, 1, 1, -1, 1]));
  aoT = {w, h, W, H, td, tc, ta, fd, fa, ok: ok1 && ok2}; return aoT; }
function drawQuad(pr){ const at = gl.getAttribLocation(pr, "q"); gl.bindBuffer(gl.ARRAY_BUFFER, quad);
  gl.enableVertexAttribArray(at); gl.vertexAttribPointer(at, 2, gl.FLOAT, false, 0, 0); gl.drawArrays(gl.TRIANGLES, 0, 6);
  gl.disableVertexAttribArray(at); }
function screenPasses(cam){ const T = aoTargets(cv.width, cv.height); if (!T.ok) return;
  gl.bindFramebuffer(gl.FRAMEBUFFER, T.fd); gl.viewport(0, 0, T.w, T.h);   // the depth of what the eye sees
  gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); gl.enable(gl.DEPTH_TEST);
  gl.useProgram(P); gl.uniform1f(u.mode, 3); gl.uniform1f(u.alpha, 1);
  for (const p of parts) { if (!p.show) continue; gl.uniform3fv(u.off, offOf(p)); bindPart(p); attribs(p); gl.drawArrays(gl.TRIANGLES, 0, p.nt); }
  gl.disableVertexAttribArray(A.n); gl.disable(gl.DEPTH_TEST);
  if (occl) aoPass(cam, T);
  if (edges) { // silhouettes: where the depth steps away, a curved face's outline, which no model edge draws
    gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, cv.width, cv.height);
    gl.useProgram(SP); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, T.td);
    const L = n => gl.getUniformLocation(SP, n);
    gl.uniform1i(L("dep"), 0); gl.uniform2f(L("px"), 1 / T.w, 1 / T.h); gl.uniform1f(L("nr"), cam.near);
    gl.uniform1f(L("fr"), cam.far); gl.uniform1f(L("persp"), persp ? 1 : 0);
    gl.enable(gl.BLEND); gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ZERO, gl.ONE);
    drawQuad(SP); gl.disable(gl.BLEND); }
  gl.useProgram(P); gl.enable(gl.DEPTH_TEST); }
function aoPass(cam, T){
  gl.bindFramebuffer(gl.FRAMEBUFFER, T.fa); gl.viewport(0, 0, T.W, T.H);
  gl.useProgram(AOP); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, T.td);
  const L = n => gl.getUniformLocation(AOP, n);
  gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, T.tc); gl.activeTexture(gl.TEXTURE0);
  gl.uniform1i(L("dep"), 0); gl.uniform1i(L("nrm"), 1); gl.uniformMatrix3fv(L("rot"), false, cam.rot);
  gl.uniform2f(L("px"), 1 / T.w, 1 / T.h); gl.uniform1f(L("nr"), cam.near); gl.uniform1f(L("fr"), cam.far);
  gl.uniform1f(L("persp"), persp ? 1 : 0); gl.uniform1f(L("tn"), cam.tn); gl.uniform1f(L("asp"), cam.a);
  gl.uniform1f(L("R"), Math.min(Math.max(rad * 0.05, 1.5), 25)); gl.uniform3fv(L("K"), KER); drawQuad(AOP);
  gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, cv.width, cv.height);   // multiply it in
  gl.useProgram(CP); gl.bindTexture(gl.TEXTURE_2D, T.ta);
  gl.uniform1i(gl.getUniformLocation(CP, "ao"), 0); gl.uniform2f(gl.getUniformLocation(CP, "px"), 1 / T.W, 1 / T.H);
  gl.uniform1f(gl.getUniformLocation(CP, "k"), 0.7);
  gl.enable(gl.BLEND); gl.blendFuncSeparate(gl.DST_COLOR, gl.ZERO, gl.ZERO, gl.ONE); drawQuad(CP); gl.disable(gl.BLEND); }
const U = n => gl.getUniformLocation(P, n),
  A = {p: gl.getAttribLocation(P, "p"), n: gl.getAttribLocation(P, "n"), t: gl.getAttribLocation(P, "t")};
const u = {vp: U("vp"), off: U("off"), sh: U("sh"), col: U("col"), metal: U("metal"), rough: U("rough"), hi: U("hi"),
  mode: U("mode"), alpha: U("alpha"), eye: U("eye"), clip: U("clip"), pickc: U("pickc"), mdl: U("mdl"), tex: U("tex")};
function f32(b64){ const b = atob(b64), a = new Uint8Array(b.length); for (let i = 0; i < b.length; i++) a[i] = b.charCodeAt(i);
  return new Float32Array(a.buffer); }
function buf(arr){ const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, arr, gl.STATIC_DRAW); return b; }
const lo = D.lo, hi = D.hi, ctr0 = [0,1,2].map(k => (lo[k] + hi[k]) / 2);
const rad = Math.hypot(...[0,1,2].map(k => hi[k] - lo[k])) / 2 || 1;
const parts = D.parts.map((q, i) => { const pos = f32(q.pos), nor = f32(q.nor), ed = f32(q.edges);
  const c = [1,3,5].map(k => parseInt(q.colour.slice(k, k + 2), 16) / 255);
  const pc = [((i + 1) & 255) / 255, (((i + 1) >> 8) & 255) / 255, 0];
  const cen = [0,1,2].map(k => (q.bbox[0][k] + q.bbox[1][k]) / 2);
  const bt = q.thread ? buf(f32(q.thread)) : null;
  return {q, bp: buf(pos), bn: buf(nor), be: buf(ed), bt, nt: pos.length / 3, ne: ed.length / 3, col: c, pc, cen, show: true, hi: 0,
    mdl: new Float32Array([1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1])}; });
// joints: each turns its parts, and everything on the joints after it, about its axis through its point
const J = D.joints || [], sliders = {};
function rotAbout(o, a, t){ const c = Math.cos(t), s = Math.sin(t), C = 1 - c, [x, y, z] = a;
  const R = [c + x*x*C, y*x*C + z*s, z*x*C - y*s, x*y*C - z*s, c + y*y*C, z*y*C + x*s, x*z*C + y*s, y*z*C - x*s, c + z*z*C];
  const t0 = o[0] - (R[0]*o[0] + R[3]*o[1] + R[6]*o[2]), t1 = o[1] - (R[1]*o[0] + R[4]*o[1] + R[7]*o[2]),
        t2 = o[2] - (R[2]*o[0] + R[5]*o[1] + R[8]*o[2]);
  return new Float32Array([R[0],R[1],R[2],0, R[3],R[4],R[5],0, R[6],R[7],R[8],0, t0,t1,t2,1]); }
function pose(){ const T = [];
  J.forEach((j, k) => { const v = (sliders[j.slider] || 0) * j.ratio;
    const ang = Math.max(j.lo, Math.min(j.hi, v)) * Math.PI / 180;
    const R = rotAbout(j.at, j.axis, ang); T[k] = j.parent >= 0 ? mul(T[j.parent], R) : R;
    j.parts.forEach(i => { parts[i].mdl = T[k]; }); });
  // parts on a joint's descendants follow it: a part not named by any joint stays put
}
const z0 = lo[2];
const gsz = rad * 4, gq = new Float32Array([ctr0[0]-gsz, ctr0[1]-gsz, z0, ctr0[0]+gsz, ctr0[1]-gsz, z0, ctr0[0]+gsz, ctr0[1]+gsz, z0,
  ctr0[0]-gsz, ctr0[1]-gsz, z0, ctr0[0]+gsz, ctr0[1]+gsz, z0, ctr0[0]-gsz, ctr0[1]+gsz, z0]);
const gb = buf(gq);
let ctr, th, ph, dist, persp = true, edges = true, sel = -1, sax = "", sct = 0.5, explode = 0;
const VIEWS = {iso: [-0.75, 0.5], front: [-Math.PI / 2, 0.0], top: [-Math.PI / 2, 1.5699], right: [0, 0.0]};
function setView(v){ [th, ph] = VIEWS[v]; ctr = ctr0.slice(); dist = rad * 2.3;
  document.querySelectorAll("[data-v]").forEach(b => b.classList.toggle("on", b.dataset.v === v)); draw(); }
const sub = (a, b) => [a[0]-b[0], a[1]-b[1], a[2]-b[2]], dot = (a, b) => a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
const cross = (a, b) => [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]];
const norm = a => { const l = Math.hypot(...a) || 1; return a.map(x => x / l); };
const eyeDir = () => [Math.cos(ph)*Math.cos(th), Math.cos(ph)*Math.sin(th), Math.sin(ph)];
function mul(A, B){ const M = new Float32Array(16); for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) {
  let x = 0; for (let k = 0; k < 4; k++) x += A[k*4+j] * B[i*4+k]; M[i*4+j] = x; } return M; }
function camera(w, h){ const ed = eyeDir(), eye = ctr.map((c, k) => c + dist * ed[k]);
  const f = norm(sub(ctr, eye)), up = Math.abs(ed[2]) > 0.999 ? [0, 1, 0] : [0, 0, 1];
  const s = norm(cross(f, up)), uu = cross(s, f);
  const near = Math.max(dist - rad * 3, dist * 0.02), far = dist + rad * 4, a = w / Math.max(h, 1);
  let Pm, tn; if (persp) { const t = 1 / Math.tan(0.38); tn = Math.tan(0.38);
    Pm = [t/a,0,0,0, 0,t,0,0, 0,0,(far+near)/(near-far),-1, 0,0,2*far*near/(near-far),0];
  } else { const hh = dist * Math.tan(0.38), ww = hh * a; tn = hh;
    Pm = [1/ww,0,0,0, 0,1/hh,0,0, 0,0,-2/(far-near),0, 0,0,-(far+near)/(far-near),1]; }
  const V = [s[0],uu[0],-f[0],0, s[1],uu[1],-f[1],0, s[2],uu[2],-f[2],0, -dot(s,eye),-dot(uu,eye),dot(f,eye),1];
  const rot = new Float32Array([s[0], uu[0], -f[0], s[1], uu[1], -f[1], s[2], uu[2], -f[2]]);   // world to eye axes
  return {VP: mul(Pm, V), eye, near, far, tn, a, rot}; }
const I4 = new Float32Array([1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1]);
const Ld = norm([0.45, -0.35, 0.82]);
const SH = new Float32Array([1,0,0,0, 0,1,0,0, -Ld[0]/Ld[2],-Ld[1]/Ld[2],0,0, z0*Ld[0]/Ld[2],z0*Ld[1]/Ld[2],z0+0.02,1]);
function bindPart(p){ gl.uniformMatrix4fv(u.mdl, false, p.mdl); }
function offOf(p){ return p.cen.map((c, k) => (c - ctr0[k]) * explode * 1.2); }
function clipv(){ if (sax === "") return [0, 0, 0, -1e9]; const k = +sax, v = [0, 0, 0];
  v[k] = 1; return [...v, lo[k] + (hi[k] - lo[k]) * sct]; }
function attribs(p){ gl.bindBuffer(gl.ARRAY_BUFFER, p.bp); gl.enableVertexAttribArray(A.p); gl.vertexAttribPointer(A.p, 3, gl.FLOAT, false, 0, 0);
  gl.bindBuffer(gl.ARRAY_BUFFER, p.bn); gl.enableVertexAttribArray(A.n); gl.vertexAttribPointer(A.n, 3, gl.FLOAT, false, 0, 0);
  if (A.t < 0) return;
  // a part with no tapped hole has no thread buffer: the attribute reads a constant zero, no thread
  if (p.bt) { gl.bindBuffer(gl.ARRAY_BUFFER, p.bt); gl.enableVertexAttribArray(A.t); gl.vertexAttribPointer(A.t, 4, gl.FLOAT, false, 0, 0); }
  else { gl.disableVertexAttribArray(A.t); gl.vertexAttrib4f(A.t, 0, 0, 0, 0); } }
function bgColor(){ return getComputedStyle(document.body).backgroundColor.match(/\d+/g).map(Number); }
function render(pick){ const w = cv.clientWidth, h = cv.clientHeight;
  const cam = camera(w, h), {VP, eye} = cam, bg = bgColor(), darkUI = bg[0] < 100;
  gl.viewport(0, 0, cv.width, cv.height);
  if (pick) gl.clearColor(0, 0, 0, 1); else gl.clearColor(0, 0, 0, 0);
  gl.clearStencil(0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT | gl.STENCIL_BUFFER_BIT);
  gl.enable(gl.DEPTH_TEST); gl.disable(gl.CULL_FACE);
  if (!pick) { // floor grid, then the model's shadow on it (once per pixel, through the stencil)
    gl.useProgram(G); gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); gl.depthMask(false);
    gl.uniformMatrix4fv(gl.getUniformLocation(G, "vp"), false, VP); gl.uniform3fv(gl.getUniformLocation(G, "ctr"), ctr0);
    gl.uniform1f(gl.getUniformLocation(G, "rad"), rad); gl.uniform1f(gl.getUniformLocation(G, "dark"), 0.15);
    const ga = gl.getAttribLocation(G, "p"); gl.bindBuffer(gl.ARRAY_BUFFER, gb); gl.enableVertexAttribArray(ga);
    gl.vertexAttribPointer(ga, 3, gl.FLOAT, false, 0, 0); gl.drawArrays(gl.TRIANGLES, 0, 6); gl.disableVertexAttribArray(ga);
    gl.useProgram(P); gl.uniformMatrix4fv(u.vp, false, VP); gl.uniformMatrix4fv(u.sh, false, SH);
    gl.uniform1f(u.mode, 1); gl.uniform1f(u.alpha, 0.2); gl.uniform3fv(u.pickc, [0, 0, 0]); gl.uniform4fv(u.clip, [0, 0, 0, -1e9]);
    gl.enable(gl.STENCIL_TEST); gl.stencilFunc(gl.EQUAL, 0, 255); gl.stencilOp(gl.KEEP, gl.KEEP, gl.INCR);
    for (const p of parts) { if (!p.show) continue; gl.uniform3fv(u.off, offOf(p)); bindPart(p); attribs(p); gl.drawArrays(gl.TRIANGLES, 0, p.nt); }
    gl.disable(gl.STENCIL_TEST); gl.disable(gl.BLEND); gl.depthMask(true); }
  gl.useProgram(P); gl.uniformMatrix4fv(u.vp, false, VP); gl.uniformMatrix4fv(u.sh, false, I4);
  gl.uniform3fv(u.eye, eye); gl.uniform4fv(u.clip, clipv());
  gl.enable(gl.POLYGON_OFFSET_FILL); gl.polygonOffset(1, 1);
  parts.forEach((p, i) => { if (!p.show) return; gl.uniform3fv(u.off, offOf(p));
    gl.uniform1f(u.mode, pick ? 2 : 0); gl.uniform3fv(u.pickc, p.pc); gl.uniform3fv(u.col, p.col);
    gl.uniform1f(u.metal, p.q.metal); gl.uniform1f(u.rough, p.q.rough); gl.uniform1f(u.tex, p.q.tex || 0); gl.uniform1f(u.hi, i === sel ? 1 : p.hi);
    bindPart(p); attribs(p); gl.drawArrays(gl.TRIANGLES, 0, p.nt); });
  gl.disable(gl.POLYGON_OFFSET_FILL);
  if (!pick && DT && (occl || edges)) screenPasses(cam);
  if (!pick && edges) { gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.uniform1f(u.mode, 1); gl.disableVertexAttribArray(A.n);
    if (A.t >= 0) { gl.disableVertexAttribArray(A.t); gl.vertexAttrib4f(A.t, 0, 0, 0, 0); }  // edges carry no thread
    for (const p of parts) { if (!p.show) continue; gl.uniform3fv(u.off, offOf(p)); bindPart(p);
      const dark = p.col[0] + p.col[1] + p.col[2] < 0.6;
      gl.uniform3fv(u.pickc, dark ? [0.55, 0.57, 0.6] : [0.05, 0.05, 0.06]);
      gl.uniform1f(u.alpha, dark ? 0.75 : (p.q.metal > 0.5 ? 0.3 : 0.55));
      gl.bindBuffer(gl.ARRAY_BUFFER, p.be); gl.enableVertexAttribArray(A.p); gl.vertexAttribPointer(A.p, 3, gl.FLOAT, false, 0, 0);
      gl.drawArrays(gl.LINES, 0, p.ne); }
    gl.disable(gl.BLEND); } }
function draw(){ const w = cv.clientWidth, h = cv.clientHeight, r = devicePixelRatio || 1;
  if (cv.width !== Math.round(w * r) || cv.height !== Math.round(h * r)) { cv.width = Math.round(w * r); cv.height = Math.round(h * r); }
  render(false); }
function pickAt(x, y){ const r = devicePixelRatio || 1; render(true); const px = new Uint8Array(4);
  gl.readPixels(Math.round(x * r), Math.round(cv.height - y * r), 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
  draw(); return px[0] + px[1] * 256 - 1; }
function select(i){ sel = i; document.querySelectorAll(".row").forEach(r => r.classList.toggle("sel", +r.dataset.i === i));
  const box = document.getElementById("info");
  if (i < 0) { box.innerHTML = '<span class="k">Click a part, here or in the view.</span>'; draw(); return; }
  const q = parts[i].q, d = [0,1,2].map(k => (q.bbox[1][k] - q.bbox[0][k]).toFixed(1)).join(" × ");
  box.innerHTML = `<b>${q.name}</b><br><span class="k">material</span> ${q.material}` +
    `<br><span class="k">mass</span> ${q.mass ? q.mass.toFixed(1) + " g" : "not given"}<br><span class="k">size</span> ${d} mm`;
  draw(); }
let drag = null, moved = false;
cv.addEventListener("pointerdown", e => { drag = {x: e.clientX, y: e.clientY, pan: e.shiftKey || e.button === 2}; moved = false;
  cv.setPointerCapture(e.pointerId); });
cv.addEventListener("pointerup", e => { if (drag && !moved) { const b = cv.getBoundingClientRect();
    const i = pickAt(e.clientX - b.left, e.clientY - b.top); select(i >= 0 && i < parts.length ? i : -1); } drag = null; });
cv.addEventListener("contextmenu", e => e.preventDefault());
cv.addEventListener("pointermove", e => { if (!drag) return; const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
  if (Math.abs(dx) + Math.abs(dy) > 2) moved = true; drag.x = e.clientX; drag.y = e.clientY;
  if (drag.pan) { const ed = eyeDir(), s = norm(cross(ed, [0, 0, 1])), up = cross(s, ed), k = dist / cv.clientHeight * 0.8;
    ctr = ctr.map((c, i) => c + (dx * s[i] - dy * up[i]) * k);
  } else { th -= dx * 0.008; ph = Math.max(-1.55, Math.min(1.5699, ph + dy * 0.008)); }
  document.querySelectorAll("[data-v]").forEach(b => b.classList.remove("on")); draw(); });
cv.addEventListener("wheel", e => { e.preventDefault(); dist *= Math.exp(e.deltaY * 0.0012); draw(); }, {passive: false});
cv.addEventListener("dblclick", () => setView("iso"));
document.querySelectorAll("[data-v]").forEach(b => b.addEventListener("click", () => setView(b.dataset.v)));
document.getElementById("fit").addEventListener("click", () => { ctr = ctr0.slice(); dist = rad * 2.3; draw(); });
document.getElementById("proj").addEventListener("click", e => { persp = !persp;
  e.target.textContent = persp ? "Perspective" : "Orthographic"; draw(); });
document.getElementById("edg").addEventListener("click", e => { edges = !edges; e.target.classList.toggle("on", edges); draw(); });
document.getElementById("occ").addEventListener("click", e => { occl = !occl && !!DT; e.target.classList.toggle("on", occl); draw(); });
if (!DT) document.getElementById("occ").classList.remove("on");
document.getElementById("sax").addEventListener("change", e => { sax = e.target.value; draw(); });
document.getElementById("sct").addEventListener("input", e => { sct = e.target.value / 1000; draw(); });
document.getElementById("exp").addEventListener("input", e => { explode = e.target.value / 1000; draw(); });
document.querySelectorAll(".row").forEach(row => { const i = +row.dataset.i;
  row.querySelector("input").addEventListener("change", e => { parts[i].show = e.target.checked; draw(); });
  row.addEventListener("click", e => { if (e.target.tagName !== "INPUT") { e.preventDefault(); select(sel === i ? -1 : i); } });
  row.addEventListener("mouseenter", () => { parts[i].hi = 1; draw(); });
  row.addEventListener("mouseleave", () => { parts[i].hi = 0; draw(); }); });
addEventListener("resize", draw);
document.getElementById("png").addEventListener("click", () => { // the view, at twice the resolution, background clear
  const w = cv.clientWidth, h = cv.clientHeight, s = 2 * (devicePixelRatio || 1);
  cv.width = Math.round(w * s); cv.height = Math.round(h * s); render(false);
  const url = cv.toDataURL("image/png"); draw();
  const a = document.createElement("a"); a.href = url;
  a.download = (document.title || "daponte").replace(/[^\w.-]+/g, "_") + ".png"; a.click(); });
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", draw);
// the joint sliders, one per slider name, in degrees from the drawn pose
(function(){ const box = document.getElementById("joints"); if (!J.length) return;
  const seen = {};
  box.innerHTML = '<div class="sub" style="margin-bottom:6px">Joints (from the drawn pose)</div>';
  J.forEach(j => { if (seen[j.slider]) return; seen[j.slider] = j; sliders[j.slider] = 0;
    const lo = Math.round(j.lo / j.ratio), hi = Math.round(j.hi / j.ratio);
    const d = document.createElement("label"); d.className = "jt";
    d.innerHTML = `<span>${j.slider}</span><span class="v">0°</span><input type="range" min="${Math.min(lo, hi)}" max="${Math.max(lo, hi)}" value="0" step="1">`;
    const inp = d.querySelector("input"), out = d.querySelector(".v");
    inp.addEventListener("input", () => { sliders[j.slider] = +inp.value; out.textContent = inp.value + "°"; pose(); draw(); });
    box.appendChild(d); });
  const b = document.createElement("button"); b.textContent = "Drawn pose"; b.style.cssText = "margin:2px 0 6px;font:inherit";
  b.addEventListener("click", () => { box.querySelectorAll("input").forEach(i => { i.value = 0; i.dispatchEvent(new Event("input")); }); });
  box.appendChild(b); pose(); })();
setView("iso");
// the page's address can set the camera: #view=front&zoom=2&focus=palm&yaw=-40&pitch=20 (for sharing a view)
(function(){ const h = new URLSearchParams(location.hash.slice(1)); if (![...h.keys()].length) return;
  if (h.get("view") && VIEWS[h.get("view")]) setView(h.get("view"));
  if (h.get("yaw")) th = +h.get("yaw") * Math.PI / 180; if (h.get("pitch")) ph = +h.get("pitch") * Math.PI / 180;
  const f = h.get("focus"); if (f) { const i = parts.findIndex(p => p.q.name === f); if (i >= 0) ctr = parts[i].cen.slice(); }
  if (h.get("zoom")) dist /= +h.get("zoom");
  if (h.get("occlusion") === "off") { occl = false; document.getElementById("occ").classList.remove("on"); }
  // #pose=elbow:30,grip:60 sets joint sliders (degrees from the drawn pose)
  (h.get("pose") || "").split(",").filter(Boolean).forEach(kv => { const [k, v] = kv.split(":");
    const name = decodeURIComponent(k); sliders[name] = +v;
    document.querySelectorAll("#joints .jt").forEach(l => { if (l.firstChild.textContent === name) {
      l.querySelector("input").value = +v; l.querySelector(".v").textContent = v + "°"; } }); });
  pose(); draw(); })();
</script></body></html>
"""

__all__ = ["meshes", "html", "look"]
