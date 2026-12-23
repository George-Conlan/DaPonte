"""A finite-element result as a heat map on the part (`daponte view` on an `fea.static` or `fea.thermal` study).

The page shows the solver's own mesh, on the finest level, coloured by the field at each node: von Mises stress,
utilisation (stress over the material's yield strength), displacement or temperature. The shape can be drawn
deformed (exaggerated by a slider) and cut by a section plane, so the stress inside shows on the cut face.

What carries load and what is excess: the "excess below" slider greys out every element working below that
fraction of the part's own peak stress, and the panel gives the share of the part's volume it is. Material that
stays grey at, say, 10% of the peak under the worst load case is a candidate to remove; what stays coloured is
the load path. (Against yield, the safety factor says how much margin the load path itself has.)

Element stresses are each element's mean over its integration points; a node's value is the volume-weighted mean
of the elements around it. That smooths the peak a little: the panel gives the study's own peak (the largest
integration-point stress) beside it.

A whole assembly (`daponte view` on an `fea.map`): each studied part's mesh is placed where its instance sits, all
on one colour scale, so the links that work hardest stand out against the rest; the other parts are drawn plain.
The excess threshold is against each part's own peak (a lightly loaded link is not all excess just because
another link carries more), and the panel lists each part's peak, safety factor and grey share.
"""

from __future__ import annotations

import base64
import json
import math
import struct
from html import escape

FACES = ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3))


def _pack(fmt: str, xs) -> str:
    return base64.b64encode(struct.pack(f"<{len(xs)}{fmt}", *xs)).decode()


def _tet_volume(a, b, c, d) -> float:
    u = [b[i] - a[i] for i in range(3)]
    v = [c[i] - a[i] for i in range(3)]
    w = [d[i] - a[i] for i in range(3)]
    return abs(u[0] * (v[1] * w[2] - v[2] * w[1]) - u[1] * (v[0] * w[2] - v[2] * w[0])
               + u[2] * (v[0] * w[1] - v[1] * w[0])) / 6


IDENTITY = ((1.0, 0.0, 0.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0))


def _one(study, m=IDENTITY) -> dict:
    """One study's mesh and fields, placed by the 3x4 transform m (mm): python lists, not yet packed."""
    if getattr(study, "field_data", None) is None or len(study.field_data) < 6:
        raise ValueError("this study kept no field to show (only fea.static and fea.thermal do)")
    part, mesh, ids, udict, evm, tdict = study.field_data[:6]
    tets = [t[:4] for t in mesh["tets"]]
    corner = sorted({n for t in tets for n in t})
    index = {n: k for k, n in enumerate(corner)}
    xyz = [tuple(sum(m[i][k] * mesh["nodes"][n][k] for k in range(3)) + m[i][3] for i in range(3)) for n in corner]
    vols = [_tet_volume(*(mesh["nodes"][n] for n in t)) for t in tets]
    # node values: the volume-weighted mean of the elements around each node
    acc = [0.0] * len(corner)
    wsum = [0.0] * len(corner)
    have_s = bool(evm)
    for e, t in enumerate(tets):
        s = evm.get(e + 1, 0.0) if have_s else 0.0
        for n in t:
            k = index[n]
            acc[k] += s * vols[e]
            wsum[k] += vols[e]
    stress = [acc[k] / wsum[k] if wsum[k] else 0.0 for k in range(len(corner))]
    disp = [tuple(sum(m[i][k] * u[k] for k in range(3)) for i in range(3))
            for u in (udict.get(ids[n], (0.0, 0.0, 0.0)) for n in corner)]
    if m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0]) \
            + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]) < 0:
        tets = [(t[0], t[2], t[1], t[3]) for t in tets]  # a mirrored instance: keep the faces' winding outward
    # the outer surface: tet faces that belong to one element only
    count: dict = {}
    for t in tets:
        for f in FACES:
            key = tuple(sorted(t[i] for i in f))
            count[key] = count.get(key, 0) + 1
    tris = []
    for t in tets:
        for f in FACES:
            tri = tuple(t[i] for i in f)
            if count[tuple(sorted(tri))] == 1:
                # wound to face out of the solid: away from the element's fourth corner
                a, b, c = (xyz[index[n]] for n in tri)
                d = xyz[index[next(n for n in t if n not in tri)]]
                u = [b[k] - a[k] for k in range(3)]
                w = [c[k] - a[k] for k in range(3)]
                nrm = (u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0])
                if sum(nrm[k] * (d[k] - a[k]) for k in range(3)) > 0:
                    tri = (tri[0], tri[2], tri[1])
                tris += [index[n] for n in tri]
    fields = {}
    yield_mpa = (study.yield_strength or 0) / 1e6
    if have_s:
        fields["stress"] = {"label": "von Mises stress", "unit": "MPa", "values": stress}
        if yield_mpa:
            fields["utilisation"] = {"label": "utilisation (stress / yield)", "unit": "% of yield",
                                     "values": [100 * s / yield_mpa for s in stress]}
    if udict:
        fields["displacement"] = {"label": "displacement", "unit": "mm",
                                  "values": [math.sqrt(u[0] ** 2 + u[1] ** 2 + u[2] ** 2) for u in disp]}
    if tdict:
        fields["temperature"] = {"label": "temperature", "unit": "°C",
                                 "values": [tdict.get(ids[n], 0.0) for n in corner]}
    el_stress = [evm.get(e + 1, 0.0) for e in range(len(tets))] if have_s else []
    return {"xyz": xyz, "disp": disp, "tris": tris, "tets": [index[n] for t in tets for n in t], "vols": vols,
            "el_stress": el_stress, "fields": fields, "yield": yield_mpa}


def _context(parts) -> tuple[list, list]:
    """The parts with no study, as plain triangles: positions and normals (mm)."""
    from .viewer import _mesh

    pos, nor = [], []
    for part in parts:
        p, n, *_ = _mesh(part.shape, 0.2, 0.3)
        pos += struct.unpack(f"<{len(base64.b64decode(p)) // 4}f", base64.b64decode(p))
        nor += struct.unpack(f"<{len(base64.b64decode(n)) // 4}f", base64.b64decode(n))
    return pos, nor


def _join(items: list, context=()) -> dict:
    """[(name, study, matrix)] as one mesh: their nodes, triangles and elements, which part each element is of."""
    xyz, disp, tris, tets, vols, es, part_of = [], [], [], [], [], [], []
    fields: dict = {}
    rows = []
    for k, (name, study, m) in enumerate(items):
        one = _one(study, m)
        off = len(xyz)
        for key, f in one["fields"].items():
            fields.setdefault(key, {"label": f["label"], "unit": f["unit"], "values": [0.0] * off})
        for key in fields:
            vals = one["fields"][key]["values"] if key in one["fields"] else [0.0] * len(one["xyz"])
            fields[key]["values"] += vals
        xyz += one["xyz"]
        disp += one["disp"]
        tris += [i + off for i in one["tris"]]
        tets += [i + off for i in one["tets"]]
        vols += one["vols"]
        es += one["el_stress"]
        part_of += [k] * len(one["vols"])
        fine = study.fine
        rows.append({"name": name, "peak": fine.extra.get("stress"), "yield": one["yield"],
                     "converged": study.converged, "elements": len(one["vols"]), "material": study.material})
    cpos, cnor = _context(context) if context else ([], [])
    return {
        "nodes": _pack("f", [c for p in xyz for c in p]),
        "disp": _pack("f", [c for u in disp for c in u]),
        "tris": _pack("I", tris),
        "tets": _pack("I", tets),
        "vols": _pack("f", vols),
        "el_stress": _pack("f", es),
        "part_of": _pack("I", part_of),
        "parts": rows,
        "ctx_pos": _pack("f", cpos),
        "ctx_nor": _pack("f", cnor),
        "fields": {k: {"label": f["label"], "unit": f["unit"], "values": _pack("f", f["values"])}
                   for k, f in fields.items()},
        "elements": len(vols),
    }


def data(study) -> dict:
    """The page's data from a study: nodes, their displacement, each field at each node, the outer triangles, and
    each element (its corners, volume and stress) for the section cut and the volume shares."""
    out = _join([("part", study, IDENTITY)])
    fine = study.fine
    yield_mpa = out["parts"][0]["yield"]
    out.update({
        "yield": yield_mpa,
        "peak": fine.extra.get("stress"),
        "peak_at": list(study.location) if study.location else None,
        "max_disp": fine.extra.get("disp"),
        "material": study.material,
        "kind": study.kind,
        "report": study.report(),
        "converged": study.converged,
    })
    return out


def map_data(fmap) -> dict:
    """An fea.map: its studies placed in the assembly, the other instances as plain context."""
    studied = {iid for iid, _, _ in fmap.entries}
    out = _join([(iid, s, m) for iid, m, s in fmap.entries],
                [i.placed for i in fmap.assembly.instances if i.id not in studied])
    peaks = [s.fine.extra.get("stress") or 0.0 for _, _, s in fmap.entries]
    k = max(range(len(peaks)), key=lambda i: peaks[i])
    worst = fmap.entries[k][2]
    out.update({"yield": out["parts"][k]["yield"], "peak": peaks[k], "peak_at": None,
                "max_disp": max(s.fine.extra.get("disp") or 0.0 for _, _, s in fmap.entries),
                "material": worst.material, "kind": "static", "report": fmap.report(),
                "converged": all(s.converged for _, _, s in fmap.entries)})
    return out


def html(title: str, study) -> str:
    d = map_data(study) if hasattr(study, "entries") else data(study)
    return PAGE.replace("__TITLE__", escape(title)).replace("__DATA__", json.dumps(d))


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root { --bg:#f4f5f7; --panel:#ffffff; --ink:#1d1d1f; --muted:#5f6368; --line:#dadce0; --accent:#1f6fd1; }
@media (prefers-color-scheme: dark) { :root { --bg:#16181c; --panel:#202329; --ink:#e8eaed; --muted:#9aa0a6;
  --line:#3c4043; --accent:#8ab4f8; } }
* { box-sizing:border-box; }
body { margin:0; font:14px/1.45 "Segoe UI", Helvetica, Arial, sans-serif; background:var(--bg); color:var(--ink);
  height:100vh; display:flex; overflow:hidden; }
#view { flex:1; position:relative; min-width:0; }
canvas { width:100%; height:100%; display:block; cursor:grab; }
canvas:active { cursor:grabbing; }
aside { width:330px; background:var(--panel); border-left:1px solid var(--line); padding:18px; overflow:auto; }
h1 { font-size:17px; margin:0 0 2px; } .sub { color:var(--muted); font-size:12px; margin-bottom:14px; }
label { display:block; font-size:12px; color:var(--muted); margin:14px 0 4px; }
select, input[type=range] { width:100%; }
select { padding:5px; border:1px solid var(--line); border-radius:6px; background:var(--panel); color:var(--ink); }
.row { display:flex; justify-content:space-between; font-size:13px; padding:3px 0; border-bottom:1px solid var(--line); }
.row b { font-weight:600; }
#bar { position:absolute; left:18px; bottom:18px; background:var(--panel); border:1px solid var(--line);
  border-radius:8px; padding:10px 12px; font-size:12px; }
#ramp { width:260px; height:14px; border-radius:3px; margin:6px 0 2px; }
#ticks { display:flex; justify-content:space-between; width:260px; color:var(--muted); }
.excess { display:inline-block; width:12px; height:12px; background:#b8bcc4; border-radius:2px; vertical-align:-2px; }
.note { font-size:12px; color:var(--muted); margin-top:14px; }
#hint { position:absolute; right:14px; top:12px; font-size:12px; color:var(--muted); }
@media (max-width: 760px) { body { flex-direction:column; height:auto; overflow:auto; }
  #view { height:62vh; } aside { width:100%; border-left:0; border-top:1px solid var(--line); } }
</style></head><body>
<div id="view"><canvas id="c"></canvas><div id="hint">drag to turn · scroll to zoom · shift-drag to pan</div>
<div id="bar"><div id="barTitle"></div><canvas id="ramp" width="260" height="14"></canvas><div id="ticks"></div>
<div id="excessKey" style="margin-top:4px"><span class="excess"></span> excess: below the threshold</div></div></div>
<aside>
<h1>__TITLE__</h1><div class="sub" id="sub"></div>
<label>Field</label><select id="field"></select>
<label>Deformation, exaggerated <span id="defv"></span></label><input id="def" type="range" min="0" max="1" step="0.01" value="0">
<label>Excess: below <span id="thrv"></span> of the peak stress</label><input id="thr" type="range" min="0" max="50" step="0.5" value="10">
<label>Section cut along <select id="axis" style="width:auto;display:inline"><option>x</option><option>y</option><option selected>z</option></select> <span id="cutv"></span></label>
<input id="cut" type="range" min="0" max="1" step="0.002" value="1">
<div style="margin-top:16px" id="stats"></div>
<div class="note" id="report"></div>
</aside>
<script>
const D = __DATA__;
const f32 = s => new Float32Array(Uint8Array.from(atob(s), c => c.charCodeAt(0)).buffer);
const u32 = s => new Uint32Array(Uint8Array.from(atob(s), c => c.charCodeAt(0)).buffer);
const P = f32(D.nodes), U = f32(D.disp), TRI = u32(D.tris), TET = u32(D.tets), VOL = f32(D.vols), ES = f32(D.el_stress);
const PART = u32(D.part_of), CP = f32(D.ctx_pos), CN = f32(D.ctx_nor), NP = D.parts.length;
const FIELDS = {}; for (const k in D.fields) FIELDS[k] = Object.assign({}, D.fields[k], {v: f32(D.fields[k].values)});
const N = P.length / 3;
const sel = document.getElementById('field');
for (const k in FIELDS) { const o = document.createElement('option'); o.value = k; o.textContent = FIELDS[k].label; sel.appendChild(o); }
if (FIELDS.utilisation) sel.value = 'utilisation';
const hasStress = ES.length > 0;
const esPeakOf = new Array(NP).fill(0); for (let e = 0; e < ES.length; e++) esPeakOf[PART[e]] = Math.max(esPeakOf[PART[e]], ES[e]);
if (!hasStress) { document.getElementById('thr').disabled = true; document.getElementById('excessKey').style.display = 'none'; }
document.getElementById('sub').textContent = `${D.kind} FEA · ${NP > 1 ? NP + ' parts' : D.material} · ${D.elements.toLocaleString()} elements` +
  (D.converged ? ' · converged' : ' · NOT converged');
document.getElementById('report').textContent = D.report;

// the model's extent
let lo = [1e30, 1e30, 1e30], hi = [-1e30, -1e30, -1e30];
for (let i = 0; i < N; i++) for (let k = 0; k < 3; k++) { lo[k] = Math.min(lo[k], P[3*i+k]); hi[k] = Math.max(hi[k], P[3*i+k]); }
for (let i = 0; i < CP.length / 3; i++) for (let k = 0; k < 3; k++) { lo[k] = Math.min(lo[k], CP[3*i+k]); hi[k] = Math.max(hi[k], CP[3*i+k]); }
const centre = lo.map((v, k) => (v + hi[k]) / 2), size = Math.max(...hi.map((v, k) => v - lo[k]));
let umax = 0; for (let i = 0; i < N; i++) umax = Math.max(umax, Math.hypot(U[3*i], U[3*i+1], U[3*i+2]));
const defMax = umax > 0 ? 0.12 * size / umax : 0;   // full slider: the largest displacement shown as 12% of the part

// colour ramp (perceptual, blue -> green -> yellow -> red)
const STOPS = [[0.18,0.27,0.62],[0.13,0.52,0.86],[0.15,0.72,0.62],[0.55,0.82,0.30],[0.98,0.82,0.20],[0.96,0.45,0.14],[0.80,0.10,0.12]];
function ramp(t) { t = Math.min(1, Math.max(0, t)) * (STOPS.length - 1); const i = Math.min(STOPS.length - 2, Math.floor(t)), f = t - i;
  return STOPS[i].map((a, k) => a + (STOPS[i+1][k] - a) * f); }

// geometry: the outer skin, plus each cut element's slice when sectioned (rebuilt on change)
const gl = document.getElementById('c').getContext('webgl', {antialias: true});
const VS = `attribute vec3 p; attribute vec3 u; attribute vec3 n; attribute float s; attribute float g;
uniform mat4 M; uniform float k; varying vec3 vn; varying float vs; varying float vg;
void main(){ vn = n; vs = s; vg = g; gl_Position = M * vec4(p + k*u, 1.0); }`;
const FS = `precision highp float; varying vec3 vn; varying float vs; varying float vg; uniform vec3 L;
uniform sampler2D R;
void main(){ vec3 c = vg > 1.5 ? vec3(0.40,0.42,0.46) : vg > 0.5 ? vec3(0.72,0.74,0.77) : texture2D(R, vec2(clamp(vs,0.0,1.0), 0.5)).rgb;
  float d = abs(dot(normalize(vn), L)); gl_FragColor = vec4(c * (0.42 + 0.62*d), 1.0); }`;
function sh(t, s) { const o = gl.createShader(t); gl.shaderSource(o, s); gl.compileShader(o); return o; }
const prog = gl.createProgram(); gl.attachShader(prog, sh(gl.VERTEX_SHADER, VS)); gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, FS));
gl.linkProgram(prog); gl.useProgram(prog);
const loc = n => gl.getAttribLocation(prog, n), uni = n => gl.getUniformLocation(prog, n);
const bufs = {}; for (const a of ['p','u','n','s','g']) bufs[a] = gl.createBuffer();
const rampTex = gl.createTexture(); { const px = new Uint8Array(256*4);
  for (let i = 0; i < 256; i++) { const c = ramp(i/255); px.set([c[0]*255, c[1]*255, c[2]*255, 255], 4*i); }
  gl.bindTexture(gl.TEXTURE_2D, rampTex); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 256, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, px);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE); }
let count = 0;

function nodeExcess() {   // per node: is every element around it below the threshold?
  const f = +document.getElementById('thr').value / 100, ex = new Uint8Array(N).fill(1);
  if (!hasStress || f <= 0) return new Uint8Array(N);
  for (let e = 0; e < VOL.length; e++) if (ES[e] >= f * esPeakOf[PART[e]]) for (let j = 0; j < 4; j++) ex[TET[4*e+j]] = 0;
  return ex;
}
function build() {
  const F = FIELDS[sel.value], v = F.v; let vmin = Infinity, vmax = -Infinity;
  for (let i = 0; i < N; i++) { vmin = Math.min(vmin, v[i]); vmax = Math.max(vmax, v[i]); }
  if (sel.value === 'utilisation' || sel.value === 'stress' || sel.value === 'displacement') vmin = 0;
  const span = (vmax - vmin) || 1, ex = nodeExcess();
  const ax = {x:0, y:1, z:2}[document.getElementById('axis').value], t = +document.getElementById('cut').value;
  const cutAt = lo[ax] + t * (hi[ax] - lo[ax]), cutting = t < 0.999;
  const p = [], u = [], n = [], s = [], g = [];
  const push = (i, nn) => { p.push(P[3*i], P[3*i+1], P[3*i+2]); u.push(U[3*i], U[3*i+1], U[3*i+2]); n.push(...nn);
    s.push((v[i] - vmin) / span); g.push(ex[i]); };
  for (let k = 0; k < TRI.length; k += 3) {
    const a = TRI[k], b = TRI[k+1], c = TRI[k+2];
    if (cutting && (P[3*a+ax] > cutAt || P[3*b+ax] > cutAt || P[3*c+ax] > cutAt)) continue;
    const e1 = [0,1,2].map(j => P[3*b+j] - P[3*a+j]), e2 = [0,1,2].map(j => P[3*c+j] - P[3*a+j]);
    const nn = [e1[1]*e2[2]-e1[2]*e2[1], e1[2]*e2[0]-e1[0]*e2[2], e1[0]*e2[1]-e1[1]*e2[0]];
    push(a, nn); push(b, nn); push(c, nn);
  }
  for (let t = 0; t < CP.length; t += 9) {   // the parts with no study, plain
    if (cutting && (CP[t+ax] > cutAt || CP[t+3+ax] > cutAt || CP[t+6+ax] > cutAt)) continue;
    for (let j = t; j < t + 9; j += 3) { p.push(CP[j], CP[j+1], CP[j+2]); u.push(0, 0, 0); n.push(CN[j], CN[j+1], CN[j+2]); s.push(0); g.push(2); }
  }
  if (cutting) {   // the section: each element the plane crosses, sliced, coloured by its nodes
    const nn = [0,0,0]; nn[ax] = 1;
    for (let e = 0; e < VOL.length; e++) {
      const q = [TET[4*e], TET[4*e+1], TET[4*e+2], TET[4*e+3]], dd = q.map(i => P[3*i+ax] - cutAt);
      if (Math.min(...dd) >= 0 || Math.max(...dd) <= 0) continue;
      const pts = [];
      for (let i = 0; i < 4; i++) for (let j = i+1; j < 4; j++) if ((dd[i] < 0) !== (dd[j] < 0)) {
        const w = dd[i] / (dd[i] - dd[j]), A = q[i], B = q[j];
        pts.push({x: [0,1,2].map(k => P[3*A+k] + w*(P[3*B+k]-P[3*A+k])), u: [0,1,2].map(k => U[3*A+k] + w*(U[3*B+k]-U[3*A+k])),
                  s: ((v[A] + w*(v[B]-v[A])) - vmin) / span, g: (ex[A] && ex[B]) ? 1 : 0});
      }
      const o = [0,1,2].filter(k => k !== ax), cx = pts.reduce((a, r) => a + r.x[o[0]], 0) / pts.length,
            cy = pts.reduce((a, r) => a + r.x[o[1]], 0) / pts.length;
      pts.sort((A, B) => Math.atan2(A.x[o[1]]-cy, A.x[o[0]]-cx) - Math.atan2(B.x[o[1]]-cy, B.x[o[0]]-cx));
      for (let i = 1; i + 1 < pts.length; i++) for (const r of [pts[0], pts[i], pts[i+1]]) {
        p.push(...r.x); u.push(...r.u); n.push(...nn); s.push(r.s); g.push(r.g);
      }
    }
  }
  const put = (name, arr, size) => { gl.bindBuffer(gl.ARRAY_BUFFER, bufs[name]); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(arr), gl.STATIC_DRAW);
    const l = loc(name); gl.enableVertexAttribArray(l); gl.vertexAttribPointer(l, size, gl.FLOAT, false, 0, 0); };
  put('p', p, 3); put('u', u, 3); put('n', n, 3); put('s', s, 1); put('g', g, 1);
  count = p.length / 3;
  // the colour bar and the panel
  document.getElementById('barTitle').textContent = `${F.label} (${F.unit})`;
  const rc = document.getElementById('ramp').getContext('2d');
  for (let i = 0; i < 260; i++) { const c = ramp(i/259); rc.fillStyle = `rgb(${c[0]*255|0},${c[1]*255|0},${c[2]*255|0})`; rc.fillRect(i, 0, 1, 14); }
  const fmt = x => Math.abs(x) >= 100 ? x.toFixed(0) : Math.abs(x) >= 10 ? x.toFixed(1) : x.toPrecision(2);
  document.getElementById('ticks').innerHTML = [0, .25, .5, .75, 1].map(f => `<span>${fmt(vmin + f*span)}</span>`).join('');
  document.getElementById('cutv').textContent = cutting ? `at ${cutAt.toFixed(1)} mm` : '(off)';
  stats(vmax);
  draw();
}
function stats(vmax) {
  const rows = [];
  if (D.peak != null) rows.push(['peak von Mises (solver)', `${D.peak.toPrecision(4)} MPa`]);
  if (D.yield) rows.push(['yield strength', `${D.yield.toPrecision(4)} MPa`]);
  if (D.peak != null && D.yield) rows.push(['safety factor', (D.yield / D.peak).toPrecision(3)]);
  if (D.max_disp != null) rows.push(['largest displacement', `${D.max_disp.toPrecision(3)} mm`]);
  if (FIELDS.temperature) { const t = FIELDS.temperature.v; let a = Infinity, b = -Infinity; for (const x of t) { a = Math.min(a, x); b = Math.max(b, x); }
    rows.push(['temperature', `${a.toFixed(1)} … ${b.toFixed(1)} °C`]); }
  if (hasStress) {
    const total = VOL.reduce((a, b) => a + b, 0), bands = [0.05, 0.10, 0.25, 0.5];
    const below = f => { let v = 0; for (let e = 0; e < VOL.length; e++) if (ES[e] < f * esPeakOf[PART[e]]) v += VOL[e]; return v; };
    for (const f of bands) rows.push([`volume below ${f*100}% of ${NP > 1 ? 'its part\'s' : 'the'} peak`, `${(100 * below(f) / total).toFixed(0)}%`]);
    const thr = +document.getElementById('thr').value;
    if (thr > 0) rows.push([`<b>grey (excess) now</b>`, `<b>${(100 * below(thr / 100) / total).toFixed(0)}% of the volume</b>`]);
    if (NP > 1) {   // each part: its peak, safety and grey share
      const vol = new Array(NP).fill(0), grey = new Array(NP).fill(0);
      for (let e = 0; e < VOL.length; e++) { vol[PART[e]] += VOL[e]; if (ES[e] < thr / 100 * esPeakOf[PART[e]]) grey[PART[e]] += VOL[e]; }
      rows.push(['<b>part</b>', '<b>peak · safety · grey</b>']);
      D.parts.forEach((r, k) => rows.push([r.name + (r.converged ? '' : ' *'),
        `${r.peak.toPrecision(3)} MPa · ${r.yield ? (r.yield / r.peak).toPrecision(3) : '–'} · ${(100 * grey[k] / vol[k]).toFixed(0)}%`]));
      if (D.parts.some(r => !r.converged)) rows.push(['* peak stress not converged', '']);
    }
  }
  document.getElementById('stats').innerHTML = rows.map(r => `<div class="row"><span>${r[0]}</span><span>${r[1]}</span></div>`).join('');
  document.getElementById('thrv').textContent = `${document.getElementById('thr').value}%`;
  document.getElementById('defv').textContent = defMax ? `×${(+document.getElementById('def').value * defMax).toFixed(0)}` : '(none)';
}

// camera
let yaw = -0.7, pitch = 0.45, dist = 2.1 * size, pan = [0, 0];
function mul(a, b) { const r = new Array(16).fill(0); for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) for (let k = 0; k < 4; k++) r[j*4+i] += a[k*4+i] * b[j*4+k]; return r; }
function draw() {
  const cv = gl.canvas, w = cv.clientWidth * devicePixelRatio, h = cv.clientHeight * devicePixelRatio;
  if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
  gl.viewport(0, 0, w, h);
  const bg = getComputedStyle(document.body).backgroundColor.match(/\d+/g).map(x => x / 255);
  gl.clearColor(bg[0], bg[1], bg[2], 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); gl.enable(gl.DEPTH_TEST);
  const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
  // Z up: turn about Z, then tilt
  const R = [cy, -sy*sp, sy*cp, 0,  sy, cy*sp, -cy*cp, 0,  0, cp, sp, 0,  0, 0, 0, 1];
  const T = [1,0,0,0, 0,1,0,0, 0,0,1,0, -centre[0], -centre[1], -centre[2], 1];
  const V = [1,0,0,0, 0,1,0,0, 0,0,1,0, pan[0], pan[1], -dist, 1];
  const f = 1 / Math.tan(0.4), near = dist / 50, far = dist * 10, asp = w / h;
  const Pm = [f/asp,0,0,0, 0,f,0,0, 0,0,(far+near)/(near-far),-1, 0,0,2*far*near/(near-far),0];
  gl.uniformMatrix4fv(uni('M'), false, new Float32Array(mul(Pm, mul(V, mul(R, T)))));
  gl.uniform1f(uni('k'), +document.getElementById('def').value * defMax);
  const L = [0.35, 0.55, 0.75].map(x => x / Math.hypot(0.35, 0.55, 0.75));
  // light from the viewer's side, in model space
  gl.uniform3fv(uni('L'), [R[0]*L[0] + R[1]*L[1] + R[2]*L[2], R[4]*L[0] + R[5]*L[1] + R[6]*L[2], R[8]*L[0] + R[9]*L[1] + R[10]*L[2]]);
  gl.drawArrays(gl.TRIANGLES, 0, count);
}
const cv = gl.canvas; let drag = null;
cv.addEventListener('pointerdown', e => { drag = {x: e.clientX, y: e.clientY, pan: e.shiftKey || e.button === 2}; cv.setPointerCapture(e.pointerId); });
cv.addEventListener('pointermove', e => { if (!drag) return; const dx = e.clientX - drag.x, dy = e.clientY - drag.y; drag.x = e.clientX; drag.y = e.clientY;
  if (drag.pan) { pan[0] += dx * dist / 900; pan[1] -= dy * dist / 900; } else { yaw += dx * 0.008; pitch = Math.max(-1.5, Math.min(1.5, pitch + dy * 0.008)); } draw(); });
cv.addEventListener('pointerup', () => drag = null);
cv.addEventListener('contextmenu', e => e.preventDefault());
cv.addEventListener('wheel', e => { e.preventDefault(); dist *= Math.exp(e.deltaY * 0.001); draw(); }, {passive: false});
for (const id of ['field', 'thr', 'axis', 'cut']) document.getElementById(id).addEventListener('input', build);
document.getElementById('def').addEventListener('input', () => { stats(); draw(); });
addEventListener('resize', draw);
build();
</script></body></html>
"""

__all__ = ["data", "html"]
