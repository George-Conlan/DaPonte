// Drag to edit (roadmap item 191a): handles over a Da Ponte view page, run inside VS Code's webview.
// The page draws the model; this script adds an arrow per dimension at the place it moves the model. Dragging the
// arrow's knob sends the new value to the extension, which rewrites that number in the source and builds again.
// It reads the page's own camera (camera(), th, ph, dist, ctr, rad), so it must run after the page's script.
(function () {
  "use strict";
  const vs = typeof acquireVsCodeApi === "function" ? acquireVsCodeApi() : null;
  const G = window.DAPONTE_DRAG || { handles: [], idle: [], note: "" };
  const NS = "http://www.w3.org/2000/svg";

  // the camera as it was before the model was built again
  const st = vs && vs.getState();
  if (st && st.cam) { th = st.cam.th; ph = st.cam.ph; dist = st.cam.dist; ctr = st.cam.ctr; persp = st.cam.persp; draw(); }

  const css = document.createElement("style");
  css.textContent = `
    #vd-svg { position: fixed; pointer-events: none; z-index: 5; overflow: visible }
    #vd-svg .knob { pointer-events: auto; cursor: grab; fill: #f7a01d; stroke: #fff; stroke-width: 2 }
    #vd-svg .knob.flat { fill: #888; cursor: not-allowed }
    #vd-svg .shaft { stroke: #f7a01d; stroke-width: 2.5 }
    #vd-svg .lbl { font: 12px system-ui, sans-serif; fill: #111; paint-order: stroke; stroke: #fff; stroke-width: 3 }
    #vd-box { position: fixed; left: 10px; bottom: 60px; max-width: 250px; z-index: 6; max-height: 45vh; overflow: auto; min-width: 220px;
              background: rgba(255,255,255,.92); color: #111; border-radius: 8px; padding: 8px 10px;
              font: 12px system-ui, sans-serif; box-shadow: 0 2px 10px rgba(0,0,0,.2) }
    #vd-box h4 { margin: 0 0 6px; font-size: 12px } #vd-box .r { display: flex; gap: 6px; align-items: center; margin: 2px 0 }
    #vd-box .n { flex: 1 } #vd-box input { width: 72px; font: inherit } #vd-box .k { color: #666 }
    #vd-box .st { margin-top: 6px; color: #a35a00 } #vd-box .r:hover { background: rgba(247,160,29,.15) }`;
  document.head.appendChild(css);

  const svg = document.createElementNS(NS, "svg");
  svg.id = "vd-svg";
  document.body.appendChild(svg);
  const box = document.createElement("div");
  box.id = "vd-box";
  document.body.appendChild(box);

  const snap = (h, v) => Math.round(v / h.step) * h.step;
  const shown = (h, v) => { const s = snap(h, v).toFixed(h.decimals); return (s.includes(".") ? s.replace(/0+$/, "").replace(/\.$/, "") : s); };
  let lit = null;                 // the handle under the pointer (its row in the box lights too)
  let held = null;                // {h, x0, y0, sx, sy, len, value}

  function send(h, value) {
    if (!vs || Math.abs(value - h.value) < h.step / 2) return;
    status("building with " + h.label + " = " + shown(h, value) + " " + h.unit + "…");
    vs.postMessage({ type: "set", key: h.key, value: snap(h, value) });
  }

  function status(text) { const s = box.querySelector(".st"); if (s) s.textContent = text; }

  // the box: every dimension, typed in as well as dragged; those that do not shape this model, listed apart
  box.innerHTML = "<h4>Dimensions</h4>" + (G.handles.length ? "" : '<div class="k">No dimension written in this file shapes the model.</div>');
  for (const h of G.handles) {
    const r = document.createElement("label");
    r.className = "r";
    r.innerHTML = `<span class="n">${h.label} <span class="k">line ${h.line}</span></span><input type="number" step="${h.step}" value="${shown(h, h.value)}"><span>${h.unit}</span>`;
    const inp = r.querySelector("input");
    inp.addEventListener("keydown", e => { if (e.key === "Enter") send(h, +inp.value); });
    inp.addEventListener("change", () => send(h, +inp.value));
    r.addEventListener("mouseenter", () => { lit = h; });
    r.addEventListener("mouseleave", () => { lit = null; });
    h.row = r;
    box.appendChild(r);
  }
  if (G.idle.length) {
    const d = document.createElement("div");
    d.className = "k";
    d.style.marginTop = "6px";
    d.textContent = "Not shaping this model: " + G.idle.join(", ");
    box.appendChild(d);
  }
  const s = document.createElement("div");
  s.className = "st";
  s.textContent = G.note || "";
  box.appendChild(s);
  addEventListener("message", e => { if (e.data && e.data.type === "status") status(e.data.text); });

  function project(VP, p, w, h) {
    const x = p[0], y = p[1], z = p[2];
    const cx = VP[0] * x + VP[4] * y + VP[8] * z + VP[12], cy = VP[1] * x + VP[5] * y + VP[9] * z + VP[13];
    const cw = VP[3] * x + VP[7] * y + VP[11] * z + VP[15];
    return [(cx / cw + 1) / 2 * w, (1 - cy / cw) / 2 * h, cw];
  }

  // one arrow per handle: a shaft from where the dimension acts, a knob to drag, the value beside it
  for (const h of G.handles) {
    h.shaft = document.createElementNS(NS, "line"); h.shaft.setAttribute("class", "shaft");
    h.knob = document.createElementNS(NS, "circle"); h.knob.setAttribute("class", "knob"); h.knob.setAttribute("r", "7");
    h.text = document.createElementNS(NS, "text"); h.text.setAttribute("class", "lbl");
    svg.append(h.shaft, h.knob, h.text);
    h.knob.addEventListener("pointerdown", e => {
      if (!h.len || h.len < 10) return;           // the arrow points at the eye: turn the view to drag it
      e.stopPropagation(); e.preventDefault();
      h.knob.setPointerCapture(e.pointerId);
      held = { h, x0: e.clientX, y0: e.clientY, value: h.value };
      h.knob.style.cursor = "grabbing";
    });
    h.knob.addEventListener("pointermove", e => {
      if (!held || held.h !== h) return;
      const along = ((e.clientX - held.x0) * h.ux + (e.clientY - held.y0) * h.uy) / h.len * h.reach;  // mm along dir
      held.value = h.value + along / h.rate;
    });
    h.knob.addEventListener("pointerup", () => {
      if (!held || held.h !== h) return;
      const v = held.value;
      held = null;
      h.knob.style.cursor = "";
      send(h, v);
    });
  }

  let saved = "";
  function frame() {
    const r = cv.getBoundingClientRect(), w = cv.clientWidth, hgt = cv.clientHeight;
    Object.assign(svg.style, { left: r.left + "px", top: r.top + "px", width: w + "px", height: hgt + "px" });
    svg.setAttribute("viewBox", `0 0 ${w} ${hgt}`);
    const VP = camera(w, hgt).VP;
    const reach = rad * 0.16;
    for (const h of G.handles) {
      const a = project(VP, h.anchor, w, hgt), b = project(VP, h.anchor.map((c, k) => c + h.dir[k] * reach), w, hgt);
      h.reach = reach;
      h.len = Math.hypot(b[0] - a[0], b[1] - a[1]);
      h.ux = (b[0] - a[0]) / (h.len || 1); h.uy = (b[1] - a[1]) / (h.len || 1);
      const off = held && held.h === h ? (held.value - h.value) * h.rate / reach * h.len : 0;
      const kx = b[0] + h.ux * off, ky = b[1] + h.uy * off;
      const behind = a[2] <= 0;
      for (const el of [h.shaft, h.knob, h.text]) el.style.display = behind ? "none" : "";
      h.shaft.setAttribute("x1", a[0]); h.shaft.setAttribute("y1", a[1]); h.shaft.setAttribute("x2", kx); h.shaft.setAttribute("y2", ky);
      h.knob.setAttribute("cx", kx); h.knob.setAttribute("cy", ky);
      h.knob.classList.toggle("flat", h.len < 10);
      h.knob.setAttribute("r", lit === h || (held && held.h === h) ? "9" : "7");
      h.text.setAttribute("x", kx + 11); h.text.setAttribute("y", ky + 4);
      const v = held && held.h === h ? held.value : h.value;
      h.text.textContent = `${h.label} ${shown(h, v)} ${h.unit}`;
      if (h.row) h.row.style.background = lit === h ? "rgba(247,160,29,.15)" : "";
      h.ty = ky + 4;
      h.tx = kx + 11;
    }
    // labels that would print over each other step down, one line at a time
    const placed = [];
    for (const h of [...G.handles].sort((a, b) => a.ty - b.ty)) {
      if (h.text.style.display === "none") continue;
      const wide = h.text.textContent.length * 6.5;
      let y = h.ty;
      for (let tries = 0; tries < 12 && placed.some(q => Math.abs(q.y - y) < 14 && h.tx < q.x + q.w && q.x < h.tx + wide); tries++) y += 14;
      placed.push({ x: h.tx, y, w: wide });
      h.text.setAttribute("y", y);
    }
    const cam = JSON.stringify({ th, ph, dist, ctr, persp });
    if (vs && cam !== saved) { saved = cam; vs.setState({ cam: JSON.parse(cam) }); }
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
})();
