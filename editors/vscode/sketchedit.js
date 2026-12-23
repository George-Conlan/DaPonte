// The 2D sketcher (roadmap item 191b): reading a `cad.outline(start:, segments: [...])` call out of the source,
// and writing a drawing back into it. No editor here, so Node can test it.
//
// Constraints are names, the way Da Ponte writes a sketch: a coordinate written as a number can be dragged; one written
// as a constant's name (`[w, h]`) drags that constant, so every point that shares the name moves with it (equal,
// horizontal and vertical all come from sharing a name); one worked out from others (`w / 2`) is locked. Naming
// coordinates in the sketcher adds the constant and writes its name in their place.

"use strict";

const { masked, scan, written } = require("./dragedit");

const MM = { um: 0.001, mm: 1, cm: 10, m: 1000, in: 25.4, ft: 304.8 };

/** Split `text[a..b)` at its top-level commas: [[start, end], ...] (brackets and parentheses nest). */
function parts(m, a, b) {
  const out = [];
  let depth = 0, s = a;
  for (let i = a; i < b; i++) {
    const c = m[i];
    if ("([{".includes(c)) depth++;
    else if (")]}".includes(c)) depth--;
    else if (c === "," && depth === 0) { out.push([s, i]); s = i + 1; }
  }
  if (m.slice(s, b).trim()) out.push([s, b]);
  return out.map(([x, y]) => trim(m, x, y));
}

function trim(m, a, b) {
  while (a < b && /\s/.test(m[a])) a++;
  while (b > a && /\s/.test(m[b - 1])) b--;
  return [a, b];
}

/** The index just after the bracket that closes the one at `open`. */
function closing(m, open) {
  let depth = 0;
  for (let i = open; i < m.length; i++) {
    if ("([{".includes(m[i])) depth++;
    else if (")]}".includes(m[i])) { depth--; if (depth === 0) return i + 1; }
  }
  return -1;
}

/** A named argument's value span in a call's argument list, `name: value`, or null. */
function argument(m, list, name) {
  for (const [a, b] of list) {
    const r = m.slice(a, b).match(new RegExp(`^${name}\\s*:\\s*`));
    if (r) return [a + r[0].length, b];
  }
  return null;
}

// ---------------------------------------------------------------- values

/**
 * The value in millimetres of a coordinate's expression: numbers with length units, names of constants whose value
 * is known, + - * / and brackets. null when any part is unknown (a function call, a name from elsewhere ...).
 */
function value(expr, consts) {
  const toks = expr.match(/\d[\d_]*(?:\.\d+)?(?:[eE][-+]?\d+)?|[A-Za-z_]\w*(?:\.\w+)*|[-+*/()]|\S/g) || [];
  let i = 0;
  const peek = () => toks[i];
  function primary() {
    const t = toks[i++];
    if (t === undefined) throw 0;
    if (t === "(") { const v = sum(); if (toks[i++] !== ")") throw 0; return v; }
    if (t === "-") { const v = primary(); return { n: -v.n, mm: v.mm }; }
    if (/^\d/.test(t)) {
      const n = Number(t.replace(/_/g, ""));
      if (peek() in MM) { const u = toks[i++]; return { n: n * MM[u], mm: true }; }
      return { n, mm: false };
    }
    if (/^[A-Za-z_]/.test(t) && t in consts) return { n: consts[t], mm: true };
    throw 0;
  }
  function product() {
    let v = primary();
    while (peek() === "*" || peek() === "/") {
      const op = toks[i++], w = primary();
      v = op === "*" ? { n: v.n * w.n, mm: v.mm || w.mm } : { n: v.n / w.n, mm: v.mm && !w.mm };
    }
    return v;
  }
  function sum() {
    let v = product();
    while (peek() === "+" || peek() === "-") {
      const op = toks[i++], w = product();
      v = { n: op === "+" ? v.n + w.n : v.n - w.n, mm: v.mm || w.mm };
    }
    return v;
  }
  try {
    const v = sum();
    if (i !== toks.length || !v.mm || !Number.isFinite(v.n)) return null;
    return v.n;
  } catch (_) { return null; }
}

/** The constants of a source whose value is a plain length: {name: mm}. */
function lengths(text) {
  const out = {};
  for (const d of scan(text)) if (d.kind === "length" && !d.name.includes(" ") && !(d.name in out)) out[d.name] = d.value * MM[d.unit];
  return out;
}

/**
 * One coordinate of a point: its text, where it is, its value in mm (null when unknown) and how it can move:
 * "number" (its own literal is rewritten), "name" (the constant it names is rewritten) or "locked".
 */
function coordinate(text, m, [a, b], consts, decls) {
  const t = text.slice(a, b);
  const v = value(m.slice(a, b), consts);
  let how = "locked", name = null;
  if (/^-?\s*\d[\d_.eE+-]*\s*(um|mm|cm|m|in|ft)$/.test(t.trim())) how = "number";
  else if (/^[A-Za-z_]\w*$/.test(t.trim()) && decls.some(d => d.name === t.trim())) { how = "name"; name = t.trim(); }
  return { text: t, start: a, end: b, value: v, how, name };
}

function point(text, m, span, consts, decls) {
  if (!span || m[span[0]] !== "[") return null;
  const inner = parts(m, span[0] + 1, closing(m, span[0]) - 1);
  if (inner.length !== 2) return null;
  return { x: coordinate(text, m, inner[0], consts, decls), y: coordinate(text, m, inner[1], consts, decls), start: span[0], end: span[1] };
}

/**
 * The outline call around `at` (an offset in the source), or the first in the source when `at` is outside every
 * one: {start, end, from, segments: [{kind, to, through}]}, each point as `point` gives it. null when there is none.
 */
function outline(text, at = -1) {
  const m = masked(text);
  const calls = [];
  const re = /\bcad\.outline\s*\(/g;
  let r;
  while ((r = re.exec(m))) {
    const open = r.index + r[0].length - 1, end = closing(m, open);
    if (end > 0) calls.push([r.index, open, end]);
  }
  if (!calls.length) return null;
  const hit = calls.filter(([s, , e]) => s <= at && at <= e).pop() || calls[0];
  const [s, open, end] = hit;
  const consts = lengths(text);
  const decls = scan(text).filter(d => d.kind === "length" && !d.name.includes(" "));
  const args = parts(m, open + 1, end - 1);
  const from = point(text, m, argument(m, args, "start"), consts, decls);
  const segs = argument(m, args, "segments");
  if (!from || !segs || m[segs[0]] !== "[") return null;
  const segments = [];
  for (const [a, b] of parts(m, segs[0] + 1, closing(m, segs[0]) - 1)) {
    const c = m.slice(a, b).match(/^cad\.(line|arc|tangent|spline)\s*\(/);
    if (!c) { segments.push({ kind: "unknown", text: text.slice(a, b), start: a, end: b }); continue; }
    const o = a + c[0].length - 1;
    const list = parts(m, o + 1, closing(m, o) - 1);
    const seg = { kind: c[1], start: a, end: b, to: point(text, m, argument(m, list, "to"), consts, decls), through: [] };
    const th = argument(m, list, "through");
    if (th && c[1] === "arc") seg.through = [point(text, m, th, consts, decls)];
    else if (th && c[1] === "spline" && m[th[0]] === "[") {
      seg.through = parts(m, th[0] + 1, closing(m, th[0]) - 1).map(p => point(text, m, p, consts, decls));
    }
    segments.push(seg);
  }
  return { start: s, end, from, segments, consts };
}

// ---------------------------------------------------------------- edits

/** The coordinate a reference names: {seg: -1 for the start point, else the segment's index; role: "to" or "through";
 *  k: which through point; axis: "x" or "y"}. */
function find(o, ref) {
  const p = ref.seg < 0 ? o.from : ref.role === "to" ? o.segments[ref.seg].to : o.segments[ref.seg].through[ref.k || 0];
  return p ? p[ref.axis] : null;
}

/**
 * The text edits that move coordinates to new values (mm): [{start, end, text}], applied from the end of the source
 * back so the offsets stay right. A coordinate written as a number is rewritten in place (in its own unit); one
 * that names a constant rewrites the constant (so all its uses move); a locked one is left alone.
 */
function moves(text, o, changes) {
  const decls = scan(text);
  const edits = new Map();
  for (const { ref, mm } of changes) {
    const c = find(o, ref);
    if (!c || c.how === "locked") continue;
    if (c.how === "number") {
      const u = c.text.trim().match(/(um|mm|cm|m|in|ft)$/)[1];
      const d = { value: c.value / MM[u], unit: u, kind: "length" };
      edits.set(c.start, { start: c.start, end: c.end, text: written(d, mm / MM[u]) + " " + u });
    } else {
      const d = decls.find(x => x.name === c.name);
      if (d) edits.set(d.start, { start: d.start, end: d.end, text: written(d, mm / MM[d.unit]) });
    }
  }
  return [...edits.values()].sort((a, b) => b.start - a.start);
}

/** The source with edits applied (each {start, end, text}, any order). */
function apply(text, edits) {
  for (const e of [...edits].sort((a, b) => b.start - a.start)) text = text.slice(0, e.start) + e.text + text.slice(e.end);
  return text;
}

/**
 * The edits that give some coordinates one name: a constant `name` declared before the statement the outline is in
 * (at the value of the first, in millimetres), and each coordinate's text replaced by the name. Coordinates that
 * share a name stay equal from then on: two y's named alike make a horizontal line.
 */
function naming(text, o, refs, name) {
  if (!/^[A-Za-z_]\w*$/.test(name)) throw new Error("a name is letters, digits and _ (not starting with a digit)");
  if (new RegExp(`\\bconst\\s+${name}\\b`).test(masked(text))) throw new Error(`there is already a constant named ${name}`);
  const cs = refs.map(r => find(o, r)).filter(c => c && c.value !== null);
  if (!cs.length) throw new Error("pick a coordinate whose value is known");
  const lineStart = text.lastIndexOf("\n", statementStart(text, o.start)) + 1;
  const indent = text.slice(lineStart).match(/^[ \t]*/)[0];
  const mm = cs[0].value;
  const edits = [{ start: lineStart, end: lineStart, text: `${indent}const ${name} = ${written({ value: mm, unit: "mm", kind: "length" }, mm)} mm;\n` }];
  for (const c of cs) edits.push({ start: c.start, end: c.end, text: name });
  return edits;
}

/** Where the statement holding `at` starts: after the last `;`, `{` or `}` before it at the same depth. */
function statementStart(text, at) {
  const m = masked(text);
  let depth = 0;
  for (let i = at - 1; i >= 0; i--) {
    const c = m[i];
    if (c === ")" || c === "]") depth++;
    else if (c === "(" || c === "[") { if (depth === 0) continue; depth--; }
    else if ((c === ";" || c === "{" || c === "}") && depth === 0) return i + 1;
  }
  return 0;
}

/** A new outline written out from drawn points: [[x, y], ...] in mm, closed back to the first. */
function written_outline(points, indent = "") {
  const f = v => written({ value: v, unit: "mm", kind: "length" }, v) + " mm";
  const p = q => `[${f(q[0])}, ${f(q[1])}]`;
  const segs = points.slice(1).map(q => `cad.line(to: ${p(q)})`);
  segs.push(`cad.line(to: ${p(points[0])})`);
  return `cad.outline(start: ${p(points[0])}, segments: [\n${indent}    ` + segs.join(`,\n${indent}    `) + "])";
}

// ---------------------------------------------------------------- geometry, for drawing

/** The circle through three points: [cx, cy, r], or null when they are in a line. */
function circle3(a, b, c) {
  const d = 2 * (a[0] * (b[1] - c[1]) + b[0] * (c[1] - a[1]) + c[0] * (a[1] - b[1]));
  if (Math.abs(d) < 1e-12) return null;
  const a2 = a[0] ** 2 + a[1] ** 2, b2 = b[0] ** 2 + b[1] ** 2, c2 = c[0] ** 2 + c[1] ** 2;
  const x = (a2 * (b[1] - c[1]) + b2 * (c[1] - a[1]) + c2 * (a[1] - b[1])) / d;
  const y = (a2 * (c[0] - b[0]) + b2 * (a[0] - c[0]) + c2 * (b[0] - a[0])) / d;
  return [x, y, Math.hypot(a[0] - x, a[1] - y)];
}

/**
 * The outline as polylines to draw, in mm: [{seg, pts: [[x, y], ...]}] (seg -1 is nothing; a segment whose points
 * are not all known is left out). An arc runs through its middle point; a tangent arc leaves along the last
 * segment's direction; a spline is drawn through its points (Catmull-Rom, close to the CAD's own curve).
 */
function drawn(o) {
  const at = p => p && p.x.value !== null && p.y.value !== null ? [p.x.value, p.y.value] : null;
  let cur = at(o.from), dir = null;
  const out = [];
  o.segments.forEach((s, i) => {
    const to = at(s.to);
    if (!cur || !to) { cur = to; dir = null; return; }
    let pts;
    if (s.kind === "line") pts = [cur, to];
    else if (s.kind === "arc" && at(s.through[0])) pts = arcPts(cur, at(s.through[0]), to);
    else if (s.kind === "tangent" && dir) {
      // the circle tangent to dir at cur that passes through to: its centre is on the normal at cur
      const n = [-dir[1], dir[0]], dx = to[0] - cur[0], dy = to[1] - cur[1];
      const den = 2 * (dx * n[0] + dy * n[1]);
      if (Math.abs(den) < 1e-12) pts = [cur, to];
      else {
        const t = (dx * dx + dy * dy) / den, c = [cur[0] + n[0] * t, cur[1] + n[1] * t];
        const a0 = Math.atan2(cur[1] - c[1], cur[0] - c[0]), a1 = Math.atan2(to[1] - c[1], to[0] - c[0]);
        let sweep = a1 - a0;
        const ccw = dir[0] * (cur[1] - c[1]) - dir[1] * (cur[0] - c[0]) < 0;   // moving anticlockwise round c
        if (ccw && sweep < 0) sweep += 2 * Math.PI;
        if (!ccw && sweep > 0) sweep -= 2 * Math.PI;
        pts = [];
        for (let k = 0; k <= 48; k++) { const a = a0 + sweep * k / 48; pts.push([c[0] + Math.abs(t) * Math.cos(a), c[1] + Math.abs(t) * Math.sin(a)]); }
      }
    } else if (s.kind === "spline") {
      const via = [cur, ...s.through.map(at), to];
      pts = via.includes(null) ? [cur, to] : catmull(via);
    } else pts = [cur, to];
    out.push({ seg: i, pts });
    const a = pts[pts.length - 2], b = pts[pts.length - 1], l = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
    dir = [(b[0] - a[0]) / l, (b[1] - a[1]) / l];
    cur = to;
  });
  return out;
}

function arcPts(a, m, b) {
  const c = circle3(a, m, b);
  if (!c) return [a, b];
  const ang = p => Math.atan2(p[1] - c[1], p[0] - c[0]);
  const a0 = ang(a), am = ang(m), a1 = ang(b);
  const norm = x => ((x % (2 * Math.PI)) + 2 * Math.PI) % (2 * Math.PI);
  let sweep = norm(a1 - a0);
  if (norm(am - a0) > sweep) sweep -= 2 * Math.PI;   // the middle point is the other way round
  const out = [];
  for (let k = 0; k <= 48; k++) { const t = a0 + sweep * k / 48; out.push([c[0] + c[2] * Math.cos(t), c[1] + c[2] * Math.sin(t)]); }
  return out;
}

function catmull(p) {
  const out = [p[0]];
  for (let i = 0; i < p.length - 1; i++) {
    const p0 = p[Math.max(0, i - 1)], p1 = p[i], p2 = p[i + 1], p3 = p[Math.min(p.length - 1, i + 2)];
    for (let k = 1; k <= 16; k++) {
      const t = k / 16, t2 = t * t, t3 = t2 * t;
      out.push([0, 1].map(j => 0.5 * (2 * p1[j] + (-p0[j] + p2[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t2
                                       + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t3)));
    }
  }
  return out;
}

module.exports = { outline, value, lengths, moves, naming, apply, written_outline, drawn, circle3, arcPts, find, statementStart };
