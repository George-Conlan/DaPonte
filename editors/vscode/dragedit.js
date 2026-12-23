// Drag to edit (roadmap item 191a): the parts of "Da Ponte: Edit Model in 3D" that need no editor, so Node can test them.
//
// A dimension is a number written out with a length or angle unit, in a constant (`const width = 30 mm;`) or a
// named argument (`radius: 14.9 mm`). Which ones shape the model, where a handle goes and how far it moves are found
// by building the model again with each number nudged and comparing the two meshes: a point that moved shows where
// the dimension acts and which way. Nothing in the compiler has to know about handles, so the same works whichever
// compiler builds the model.

"use strict";

// Units a handle can drag, with their size in millimetres (lengths) or degrees (angles).
const LENGTHS = { um: 0.001, mm: 1, cm: 10, m: 1000, in: 25.4, ft: 304.8 };
const ANGLES = { deg: 1, "°": 1, rad: 180 / Math.PI };
const NUMBER = String.raw`\d[\d_]*(?:\.\d+)?(?:[eE][-+]?\d+)?`;
const UNIT = String.raw`(um|mm|cm|m|in|ft|deg|rad|°)(?![A-Za-z0-9_])`;

/** The text with comments and strings blanked out (same length, so offsets still match the source). */
function masked(text) {
  let out = "";
  let i = 0;
  while (i < text.length) {
    const c = text[i];
    if (c === "/" && text[i + 1] === "/") {
      while (i < text.length && text[i] !== "\n") { out += " "; i++; }
    } else if (c === '"') {
      out += " "; i++;
      while (i < text.length && text[i] !== '"' && text[i] !== "\n") {
        if (text[i] === "\\" && i + 1 < text.length) { out += "  "; i += 2; continue; }
        out += " "; i++;
      }
      if (i < text.length && text[i] === '"') { out += " "; i++; }
    } else { out += c; i++; }
  }
  return out;
}

function lineOf(text, offset) {
  let n = 1;
  for (let i = 0; i < offset; i++) if (text.charCodeAt(i) === 10) n++;
  return n;
}

/** The name of the call an argument at `at` is inside (`cad.hole(...)` gives "hole"), or "" outside a call. */
function callOf(m, at) {
  let depth = 0;
  for (let i = at - 1; i >= 0; i--) {
    const c = m[i];
    if (c === ")" || c === "]" || c === "}") depth++;
    else if (c === "(" || c === "[" || c === "{") {
      if (depth > 0) { depth--; continue; }
      if (c !== "(") return "";
      const w = m.slice(Math.max(0, i - 60), i).match(/([A-Za-z_]\w*)\s*$/);
      return w ? w[1] : "";
    } else if (c === ";" && depth === 0) return "";
  }
  return "";
}

/**
 * The dimensions written out in a source: [{key, name, line, start, end, text, value, unit, kind}], where
 * start..end is the number (with its minus sign) to rewrite, and key names the same dimension after an edit
 * moves the text (its name and which occurrence of that name it is).
 */
function scan(text) {
  const m = masked(text);
  const found = [];
  const constant = new RegExp(String.raw`\bconst\s+([A-Za-z_]\w*)\s*(?::[^=;]*)?=\s*(-?\s*)(${NUMBER})\s*${UNIT}`, "dg");
  const named = new RegExp(String.raw`(?<![\w.])([A-Za-z_]\w*)\s*:\s*(-?\s*)(${NUMBER})\s*${UNIT}`, "dg");
  const add = (r, name) => {
    const sign = r[2].replace(/\s/g, "");
    const [numAt, end] = r.indices[3];
    const start = sign ? r.indices[2][0] : numAt;
    const unit = r[4];
    const value = (sign ? -1 : 1) * Number(r[3].replace(/_/g, ""));
    if (!Number.isFinite(value)) return;
    found.push({ name, line: lineOf(text, start), start, end, text: text.slice(start, end), value, unit,
                 kind: unit in LENGTHS ? "length" : "angle" });
  };
  let r;
  while ((r = constant.exec(m))) add(r, r[1]);
  const taken = new Set(found.map(d => d.start));
  while ((r = named.exec(m))) {
    // `const x: Length = 3 mm` is a constant, already found; a record field's type never starts with a digit
    const before = m.slice(Math.max(0, r.index - 40), r.index);
    if (/\bconst\s*$/.test(before)) continue;
    const d0 = found.length;
    add(r, callOf(m, r.index) ? callOf(m, r.index) + " " + r[1] : r[1]);
    if (found.length > d0 && taken.has(found[found.length - 1].start)) found.pop();
  }
  found.sort((a, b) => a.start - b.start);
  const seen = {};
  for (const d of found) { seen[d.name] = (seen[d.name] || 0) + 1; d.key = d.name + "#" + seen[d.name]; }
  return found;
}

/** The step to nudge a dimension by, in its own unit: about 2% of it, at least 1 mm or 2 degrees. */
function nudge(d) {
  const scale = d.kind === "length" ? LENGTHS[d.unit] : ANGLES[d.unit];
  const least = d.kind === "length" ? 1 : 2;           // mm or deg
  return Math.max(Math.abs(d.value) * 0.02, least / scale);
}

/**
 * The step a dimension snaps to when dragged, in its own unit, and the decimals that write it: 0.1 mm (0.5 mm from
 * 50 mm up), half a degree (0.005 in radians), or the same in another unit.
 */
function stepOf(d, value = d.value) {
  const scale = d.kind === "length" ? LENGTHS[d.unit] : ANGLES[d.unit];
  const inBase = value * scale;                        // mm or deg
  const stepBase = d.kind === "length" ? (Math.abs(inBase) >= 50 ? 0.5 : 0.1) : 0.5;
  const step = d.unit === "rad" ? 0.005 : stepBase / scale;   // radians step in round numbers too
  return { step, decimals: Math.max(0, Math.min(6, Math.ceil(-Math.log10(step) - 1e-9))) };
}

/** A value written back as a number in the dimension's unit, snapped to a step a person would type. */
function written(d, value) {
  const { step, decimals } = stepOf(d, value);
  const snapped = Math.round(value / step) * step;
  let s = snapped.toFixed(decimals);
  if (s.includes(".")) s = s.replace(/0+$/, "").replace(/\.$/, "");
  if (s === "-0") s = "0";
  return s;
}

/** The text with one dimension's number replaced. */
function rewritten(text, d, value) {
  return text.slice(0, d.start) + written(d, value) + text.slice(d.end);
}

// ---------------------------------------------------------------- meshes

/** A view page's parts as triangle soups in model coordinates (mm): [{name, pos: Float32Array}]. */
function pageParts(html) {
  const m = html.match(/^const D = (.*);\s*$/m);
  if (!m) throw new Error("not a Da Ponte view page (no model data in it)");
  const data = JSON.parse(m[1]);
  return data.parts.map(p => ({ name: p.name, pos: f32(p.pos) }));
}

function f32(b64) {
  const buf = Buffer.from(b64, "base64");
  return new Float32Array(buf.buffer, buf.byteOffset, Math.floor(buf.length / 4));
}

/** All the triangles of some parts in one list: [ax, ay, az, bx, ..., cz] per triangle. */
function triangles(parts) {
  let n = 0;
  for (const p of parts) n += p.pos.length;
  const out = new Float64Array(n);
  let k = 0;
  for (const p of parts) { out.set(p.pos, k); k += p.pos.length; }
  return out;
}

/** The closest point to p on triangle abc (Ericson, Real-Time Collision Detection 5.1.5). */
function closest(px, py, pz, t, i) {
  const ax = t[i], ay = t[i + 1], az = t[i + 2], bx = t[i + 3], by = t[i + 4], bz = t[i + 5];
  const cx = t[i + 6], cy = t[i + 7], cz = t[i + 8];
  const abx = bx - ax, aby = by - ay, abz = bz - az, acx = cx - ax, acy = cy - ay, acz = cz - az;
  const apx = px - ax, apy = py - ay, apz = pz - az;
  const d1 = abx * apx + aby * apy + abz * apz, d2 = acx * apx + acy * apy + acz * apz;
  if (d1 <= 0 && d2 <= 0) return [ax, ay, az];
  const bpx = px - bx, bpy = py - by, bpz = pz - bz;
  const d3 = abx * bpx + aby * bpy + abz * bpz, d4 = acx * bpx + acy * bpy + acz * bpz;
  if (d3 >= 0 && d4 <= d3) return [bx, by, bz];
  const vc = d1 * d4 - d3 * d2;
  if (vc <= 0 && d1 >= 0 && d3 <= 0) { const v = d1 / (d1 - d3); return [ax + v * abx, ay + v * aby, az + v * abz]; }
  const cpx = px - cx, cpy = py - cy, cpz = pz - cz;
  const d5 = abx * cpx + aby * cpy + abz * cpz, d6 = acx * cpx + acy * cpy + acz * cpz;
  if (d6 >= 0 && d5 <= d6) return [cx, cy, cz];
  const vb = d5 * d2 - d1 * d6;
  if (vb <= 0 && d2 >= 0 && d6 <= 0) { const w = d2 / (d2 - d6); return [ax + w * acx, ay + w * acy, az + w * acz]; }
  const va = d3 * d6 - d5 * d4;
  if (va <= 0 && d4 - d3 >= 0 && d5 - d6 >= 0) {
    const w = (d4 - d3) / ((d4 - d3) + (d5 - d6));
    return [bx + w * (cx - bx), by + w * (cy - by), bz + w * (cz - bz)];
  }
  const den = 1 / (va + vb + vc), v = vb * den, w = vc * den;
  return [ax + abx * v + acx * w, ay + aby * v + acy * w, az + abz * v + acz * w];
}

/** A grid over a mesh's triangles, to find the nearest point of the mesh within `reach` of a point. */
class Nearest {
  constructor(tris, reach) {
    this.t = tris;
    this.h = reach;
    this.cells = new Map();
    for (let i = 0; i < tris.length; i += 9) {
      let lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
      for (let v = 0; v < 9; v += 3) for (let k = 0; k < 3; k++) {
        lo[k] = Math.min(lo[k], tris[i + v + k]); hi[k] = Math.max(hi[k], tris[i + v + k]);
      }
      const a = lo.map(x => Math.floor(x / reach)), b = hi.map(x => Math.floor(x / reach));
      for (let x = a[0]; x <= b[0]; x++) for (let y = a[1]; y <= b[1]; y++) for (let z = a[2]; z <= b[2]; z++) {
        const key = x + "," + y + "," + z;
        let c = this.cells.get(key);
        if (!c) { c = []; this.cells.set(key, c); }
        c.push(i);
      }
    }
  }

  /** [distance, x, y, z] of the nearest point within reach, or null when there is none. */
  query(px, py, pz) {
    const cx = Math.floor(px / this.h), cy = Math.floor(py / this.h), cz = Math.floor(pz / this.h);
    let best = null, bd = this.h * this.h;
    const done = new Set();
    for (let x = cx - 1; x <= cx + 1; x++) for (let y = cy - 1; y <= cy + 1; y++) for (let z = cz - 1; z <= cz + 1; z++) {
      const c = this.cells.get(x + "," + y + "," + z);
      if (!c) continue;
      for (const i of c) {
        if (done.has(i)) continue;
        done.add(i);
        const q = closest(px, py, pz, this.t, i);
        const d = (q[0] - px) ** 2 + (q[1] - py) ** 2 + (q[2] - pz) ** 2;
        if (d <= bd) { bd = d; best = q; }
      }
    }
    return best ? [Math.sqrt(bd), best[0], best[1], best[2]] : null;
  }
}

/**
 * Points spread evenly over a mesh's area (about `count` of them, at least each triangle's centre), so a large
 * flat face counts for its size and not for its few corners: [[x, y, z, triangle], ...].
 */
function samples(tris, count = 6000) {
  const areas = [];
  let total = 0;
  for (let i = 0; i < tris.length; i += 9) {
    const ux = tris[i + 3] - tris[i], uy = tris[i + 4] - tris[i + 1], uz = tris[i + 5] - tris[i + 2];
    const vx = tris[i + 6] - tris[i], vy = tris[i + 7] - tris[i + 1], vz = tris[i + 8] - tris[i + 2];
    const a = 0.5 * Math.hypot(uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx);
    areas.push(a); total += a;
  }
  const out = [];
  for (let j = 0, i = 0; i < tris.length; i += 9, j++) {
    // n points per side on a triangular lattice: n(n+1)/2 points, the share of `count` its area earns
    const want = total > 0 ? areas[j] / total * count : 1;
    const n = Math.max(1, Math.round((Math.sqrt(8 * want + 1) - 1) / 2));
    for (let s = 0; s < n; s++) for (let r = 0; r < n - s; r++) {
      const u = (s + 1 / 3) / n, v = (r + 1 / 3) / n, w = 1 - u - v;
      out.push([w * tris[i] + u * tris[i + 3] + v * tris[i + 6], w * tris[i + 1] + u * tris[i + 4] + v * tris[i + 7],
                w * tris[i + 2] + u * tris[i + 5] + v * tris[i + 8], i]);
    }
  }
  return out;
}

/** The size of a mesh: the diagonal of its bounding box. */
function size(tris) {
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < tris.length; i += 3) for (let k = 0; k < 3; k++) {
    lo[k] = Math.min(lo[k], tris[i + k]); hi[k] = Math.max(hi[k], tris[i + k]);
  }
  return Math.hypot(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) || 1;
}

/**
 * Where a dimension acts: the model as built (before) against the model with the dimension changed by `step`
 * (after). Returns null when nothing moved (the dimension does not shape this model), else
 * {anchor, dir, rate, moved}: a handle at `anchor` on the model as built, dragged along the unit vector `dir`,
 * moves the surface `rate` mm per unit of the dimension; `moved` is the share of the surface that moved.
 *
 * Each point of the model as built is matched to the nearest point of the changed model; the points that moved
 * further than `tolerance` (the meshes' own chord error and some) are where the dimension acts. The handle goes on
 * the moved point nearest the middle of those that moved the commonest distance, so a face gets its handle in its
 * middle and a hole's wall gets one on the wall, not in the empty centre.
 */
function handle(before, after, step, tolerance = 0.06) {
  const reach = Math.max(4 * Math.abs(step), 0.05 * size(before), 2);
  const near = new Nearest(after, reach);
  const pts = samples(before);
  const moved = [];
  for (const p of pts) {
    const q = near.query(p[0], p[1], p[2]);
    if (q === null) { moved.push({ p, d: null, m: reach }); continue; }
    if (q[0] > tolerance) moved.push({ p, d: [q[1] - p[0], q[2] - p[1], q[3] - p[2]], m: q[0] });
  }
  // A few stray points are meshing noise, not a moved surface.
  if (moved.length < Math.max(3, pts.length * 0.002)) return null;
  const known = moved.filter(x => x.d !== null);
  if (!known.length) return null;
  // The handle goes where most of the moved surface moved alike: the commonest distance (in bins of a tenth of the
  // largest), so a side face that moves half a width wins over the rounded ends beside it that move unevenly.
  const most = Math.max(...known.map(x => x.m));
  const bins = new Map();
  for (const x of known) { const b = Math.min(9, Math.floor(x.m / most * 10)); bins.set(b, (bins.get(b) || 0) + 1); }
  let pick = 9, many = -1;
  for (const [b, n] of bins) if (n > many || (n === many && b > pick)) { pick = b; many = n; }
  const top = known.filter(x => Math.min(9, Math.floor(x.m / most * 10)) === pick);
  const mid = [0, 1, 2].map(k => top.reduce((s, x) => s + x.p[k], 0) / top.length);
  let best = top[0], bd = Infinity;
  for (const x of top) {
    const d = (x.p[0] - mid[0]) ** 2 + (x.p[1] - mid[1]) ** 2 + (x.p[2] - mid[2]) ** 2;
    if (d < bd) { bd = d; best = x; }
  }
  const len = Math.hypot(...best.d);
  const sign = step < 0 ? -1 : 1;
  return { anchor: best.p.slice(0, 3), dir: best.d.map(c => sign * c / len), rate: len / Math.abs(step), moved: moved.length / pts.length };
}

module.exports = { scan, masked, nudge, stepOf, written, rewritten, pageParts, triangles, closest, Nearest, samples, handle,
                   LENGTHS, ANGLES };
