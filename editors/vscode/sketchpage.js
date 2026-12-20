// The 2D sketcher's page (roadmap item 191b), run in VS Code's webview after sketchedit.js (as SK).
// It draws the outline the extension sends, lets its points be dragged (only the coordinates that can move: a
// number, or a constant's name, which moves every point that shares it), names coordinates, and draws new outlines.
// Every change goes to the extension as an edit of the source; the source then comes back as the drawing.
(function () {
  "use strict";
  const vs = acquireVsCodeApi();
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.getElementById("sk");
  const tip = document.getElementById("tip");
  const state = vs.getState() || {};
  let o = null;                 // the outline, as sketchedit.outline gives it
  let view = state.view || null; // {cx, cy, s}: the middle of the window in mm, and pixels per mm
  let held = null;              // a point being dragged: {refs, x0, y0, base}
  let picked = [];              // points picked for naming: [{seg, role, k}]
  let drawing = null;           // points of a new outline, in mm
  let hover = null;

  const W = () => svg.clientWidth, H = () => svg.clientHeight;
  const toPx = p => [W() / 2 + (p[0] - view.cx) * view.s, H() / 2 - (p[1] - view.cy) * view.s];
  const toMm = (x, y) => [view.cx + (x - W() / 2) / view.s, view.cy - (y - H() / 2) / view.s];
  const status = t => { document.getElementById("st").textContent = t; };
  const snapMm = v => { const step = Math.abs(v) >= 50 ? 0.5 : 0.1; return Math.round(v / step) * step; };

  // every point of the outline, with where it sits in it
  function points() {
    if (!o) return [];
    const out = [{ ref: { seg: -1 }, p: o.from }];
    o.segments.forEach((s, i) => {
      if (s.to) out.push({ ref: { seg: i, role: "to" }, p: s.to });
      (s.through || []).forEach((p, k) => { if (p) out.push({ ref: { seg: i, role: "through", k }, p, via: true }); });
    });
    return out.filter(q => q.p && q.p.x && q.p.y);
  }

  function fit() {
    const ps = points().filter(q => q.p.x.value !== null && q.p.y.value !== null).map(q => [q.p.x.value, q.p.y.value]);
    if (!ps.length) { view = { cx: 0, cy: 0, s: 4 }; return; }
    const xs = ps.map(p => p[0]), ys = ps.map(p => p[1]);
    const w = Math.max(...xs) - Math.min(...xs) || 10, h = Math.max(...ys) - Math.min(...ys) || 10;
    view = { cx: (Math.max(...xs) + Math.min(...xs)) / 2, cy: (Math.max(...ys) + Math.min(...ys)) / 2,
             s: Math.min(W() / w, H() / h) * 0.75 };
  }

  function el(name, attrs, parent = svg) {
    const e = document.createElementNS(NS, name);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    parent.appendChild(e);
    return e;
  }

  function draw() {
    if (!view) fit();
    vs.setState({ view });
    svg.innerHTML = "";
    // the grid: lines every 1, 5 or 10 mm ... at least 12 pixels apart, darker every fifth; the axes darker still
    let step = 1;
    while (step * view.s < 12) step *= step === 1 || String(step)[0] === "1" ? 5 : 2;
    const [x0, y1] = toMm(0, 0), [x1, y0] = toMm(W(), H());
    for (let x = Math.ceil(x0 / step) * step; x <= x1; x += step) {
      const px = toPx([x, 0])[0];
      el("line", { x1: px, y1: 0, x2: px, y2: H(), class: Math.abs(x) < 1e-9 ? "axis" : Math.round(x / step) % 5 ? "g" : "g5" });
    }
    for (let y = Math.ceil(y0 / step) * step; y <= y1; y += step) {
      const py = toPx([0, y])[1];
      el("line", { x1: 0, y1: py, x2: W(), y2: py, class: Math.abs(y) < 1e-9 ? "axis" : Math.round(y / step) % 5 ? "g" : "g5" });
    }
    document.getElementById("scale").textContent = `grid ${step} mm`;
    if (o) {
      for (const d of SK.drawn(o)) el("polyline", { points: d.pts.map(toPx).map(p => p.join(",")).join(" "), class: "seg" });
      for (const q of points()) {
        if (q.p.x.value === null || q.p.y.value === null) continue;
        const [px, py] = toPx([q.p.x.value, q.p.y.value]);
        const free = (q.p.x.how !== "locked") + (q.p.y.how !== "locked");
        const on = picked.some(r => same(r, q.ref));
        const c = el("circle", { cx: px, cy: py, r: q.via ? 4.5 : 6,
                                 class: "pt " + ["locked", "one", "both"][free] + (q.via ? " via" : "") + (on ? " on" : "") });
        c.addEventListener("pointerdown", e => grab(e, q));
        c.addEventListener("pointerenter", () => { hover = q; showTip(q, px, py); });
        c.addEventListener("pointerleave", () => { hover = null; tip.style.display = "none"; });
      }
    }
    if (drawing) {
      const pts = drawing.map(toPx);
      if (pts.length) el("polyline", { points: pts.map(p => p.join(",")).join(" "), class: "new" });
      pts.forEach((p, i) => el("circle", { cx: p[0], cy: p[1], r: i ? 4 : 7, class: "newpt" }));
    }
  }

  const same = (a, b) => a.seg === b.seg && (a.seg < 0 || (a.role === b.role && (a.k || 0) === (b.k || 0)));

  function showTip(q, px, py) {
    const say = c => c.how === "locked" ? `${c.text} (worked out: locked)` : c.how === "name" ? `${c.text} (moves every use of ${c.text})` : c.text;
    tip.innerHTML = `x: ${esc(say(q.p.x))}<br>y: ${esc(say(q.p.y))}`;
    Object.assign(tip.style, { display: "block", left: px + 14 + "px", top: py + 10 + "px" });
  }
  const esc = s => String(s).replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]);

  // dragging a point: each coordinate that can move follows the pointer, and every coordinate that shares its
  // constant's name moves with it, as the source will once the edit is made
  function grab(e, q) {
    e.stopPropagation();
    if (e.shiftKey) {         // pick for naming
      const i = picked.findIndex(r => same(r, q.ref));
      if (i >= 0) picked.splice(i, 1); else picked.push(q.ref);
      draw(); return;
    }
    if (q.p.x.how === "locked" && q.p.y.how === "locked") { status("this point is worked out from other values: change those"); return; }
    svg.setPointerCapture(e.pointerId);
    held = { q, x: q.p.x.value, y: q.p.y.value };
  }

  function sharing(c) {      // the coordinates that move when c does
    if (c.how === "number") return [c];
    if (c.how !== "name") return [];
    const all = [];
    for (const q of points()) for (const a of ["x", "y"]) if (q.p[a].how === "name" && q.p[a].name === c.name) all.push(q.p[a]);
    return all;
  }

  svg.addEventListener("pointermove", e => {
    const r = svg.getBoundingClientRect(), mm = toMm(e.clientX - r.left, e.clientY - r.top);
    document.getElementById("at").textContent = `${mm[0].toFixed(1)}, ${mm[1].toFixed(1)} mm`;
    if (held) {
      const { q } = held;
      if (q.p.x.how !== "locked") { const v = snapMm(mm[0]); for (const c of sharing(q.p.x)) c.value = v; }
      if (q.p.y.how !== "locked") { const v = snapMm(mm[1]); for (const c of sharing(q.p.y)) c.value = v; }
      draw();
    } else if (pan) {
      view.cx -= (e.clientX - pan.x) / view.s; view.cy += (e.clientY - pan.y) / view.s;
      pan = { x: e.clientX, y: e.clientY }; draw();
    }
  });
  let pan = null;
  svg.addEventListener("pointerdown", e => {
    if (drawing) {
      const r = svg.getBoundingClientRect(), mm = toMm(e.clientX - r.left, e.clientY - r.top).map(v => Math.round(v));
      if (drawing.length > 2 && Math.hypot(...[0, 1].map(k => mm[k] - drawing[0][k])) * view.s < 10) { finish(); return; }
      drawing.push(mm); draw(); return;
    }
    pan = { x: e.clientX, y: e.clientY }; svg.setPointerCapture(e.pointerId);
  });
  svg.addEventListener("pointerup", () => {
    pan = null;
    if (!held) return;
    const { q } = held;
    const changes = [];
    for (const a of ["x", "y"]) if (q.p[a].how !== "locked" && q.p[a].value !== held[a]) changes.push({ ref: Object.assign({ axis: a }, q.ref), mm: q.p[a].value });
    held = null;
    if (changes.length) { status("writing it into the source…"); vs.postMessage({ type: "move", changes }); }
  });
  svg.addEventListener("wheel", e => {
    e.preventDefault();
    const r = svg.getBoundingClientRect(), before = toMm(e.clientX - r.left, e.clientY - r.top);
    view.s *= Math.exp(-e.deltaY * 0.0015);
    const after = toMm(e.clientX - r.left, e.clientY - r.top);
    view.cx += before[0] - after[0]; view.cy += before[1] - after[1];
    draw();
  }, { passive: false });

  function finish() {
    const pts = drawing;
    drawing = null;
    document.getElementById("new").classList.remove("on");
    draw();
    if (pts && pts.length >= 3) { status("writing the new outline into the source…"); vs.postMessage({ type: "insert", points: pts }); }
  }

  document.getElementById("fit").addEventListener("click", () => { fit(); draw(); });
  document.getElementById("new").addEventListener("click", e => {
    if (drawing) { finish(); return; }
    drawing = []; e.target.classList.add("on");
    status("click the corners (they snap to whole millimetres); click the first again, or press Enter, to close");
  });
  addEventListener("keydown", e => {
    if (e.key === "Enter" && drawing) finish();
    if (e.key === "Escape") { drawing = null; picked = []; document.getElementById("new").classList.remove("on"); draw(); }
  });
  for (const axis of ["x", "y"]) document.getElementById("name" + axis).addEventListener("click", () => {
    const name = document.getElementById("nm").value.trim();
    if (!picked.length) { status("shift-click the points to name first"); return; }
    if (!name) { status("type the name first"); return; }
    vs.postMessage({ type: "name", name, refs: picked.map(r => Object.assign({ axis }, r)) });
    picked = [];
  });
  addEventListener("resize", draw);
  addEventListener("message", e => {
    const m = e.data;
    if (m.type === "model") {
      o = m.outline;
      if (!o && !drawing) status("no cad.outline here: press New outline to draw one at the cursor");
      else if (o) status(m.note || "drag a point; shift-click points, type a name and press Name x or Name y to make them one value");
      if (!held) draw();
    } else if (m.type === "status") status(m.text);
  });
  vs.postMessage({ type: "ready" });
})();
