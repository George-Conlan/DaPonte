// Checks for the VS Code extension's 2D sketcher (editors/vscode/sketchedit.js and sketchview.js, roadmap item
// 191b), run by tests/test_sketch_edit.py. Prints "ok" and exits 0, or names the failure and exits 1.
// With an argument, also writes the outlines it drew into that file, as a Veyra module for the test to evaluate.
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const Module = require("module");
const sk = require(path.join(__dirname, "..", "editors", "vscode", "sketchedit.js"));

const close = (a, b, tol, what) => assert.ok(Math.abs(a - b) <= tol, `${what}: ${a} is not ${b} (within ${tol})`);

// ---- values of coordinates
{
  const c = { w: 40, h: 20 };
  assert.strictEqual(sk.value("40 mm", c), 40);
  assert.strictEqual(sk.value("4 cm", c), 40);
  assert.strictEqual(sk.value("w / 2", c), 20);
  assert.strictEqual(sk.value("h + 10 mm", c), 30);
  assert.strictEqual(sk.value("-(w - 1 in)", c), -(40 - 25.4));
  assert.strictEqual(sk.value("2 * w + h", c), 100);
  assert.strictEqual(sk.value("w * h", c), 800);          // not a length, but its value is known; drawn as given
  assert.strictEqual(sk.value("3", c), null, "a bare number is not a length");
  assert.strictEqual(sk.value("other", c), null, "an unknown name");
  assert.strictEqual(sk.value("f(w)", c), null, "a call");
}

// ---- reading outlines out of a source: the turbojet's three
const tj = fs.readFileSync(path.join(__dirname, "..", "examples", "turbojet.vey"), "utf8");
{
  const hub = sk.outline(tj, tj.indexOf("const hub") + 40);
  assert.deepStrictEqual(hub.segments.map(s => s.kind), ["line", "line", "spline", "line"]);
  assert.deepStrictEqual([hub.segments[2].to.x.value, hub.segments[2].to.y.value], [7, 24]);
  assert.deepStrictEqual(hub.segments[2].through.map(p => [p.x.value, p.y.value]), [[20, 5], [11, 11]]);
  const wall = sk.outline(tj, tj.indexOf("const wall") + 40);
  assert.deepStrictEqual(wall.segments.map(s => s.kind), ["arc", "line", "arc"]);
  assert.strictEqual(wall.from.x.how, "number");
  // the drawing: each arc ends where it should and passes through its middle point
  const d = sk.drawn(wall);
  for (const [i, end, via] of [[0, [34, -9.4], [20, -2.4]], [2, [6.5, -0.6], [20, -3.6]]]) {
    const pts = d.find(x => x.seg === i).pts;
    close(Math.hypot(pts[pts.length - 1][0] - end[0], pts[pts.length - 1][1] - end[1]), 0, 1e-9, `arc ${i} ends at its point`);
    close(Math.min(...pts.map(p => Math.hypot(p[0] - via[0], p[1] - via[1]))), 0, 0.5, `arc ${i} passes its middle point`);
  }
}

// ---- a tangent arc leaves along the line before it
{
  const src = "module m {\n    const plate = cad.outline(start: [0 mm, 0 mm], segments: [cad.line(to: [20 mm, 0 mm]), cad.tangent(to: [30 mm, 10 mm]), cad.line(to: [0 mm, 10 mm])]);\n}\n";
  const d = sk.drawn(sk.outline(src));
  const arc = d.find(x => x.seg === 1).pts;
  const dx = arc[1][0] - arc[0][0], dy = arc[1][1] - arc[0][1];
  close(Math.abs(dy / Math.hypot(dx, dy)), 0, 0.02, "the tangent arc starts along +x");
  assert.ok(dx > 0, "and forward");
  close(arc[arc.length - 1][0], 30, 1e-9, "it ends at x 30"); close(arc[arc.length - 1][1], 10, 1e-9, "and y 10");
  // a quarter circle of radius 10 about (20, 10): every point 10 from the centre
  for (const p of arc) close(Math.hypot(p[0] - 20, p[1] - 10), 10, 1e-9, "on the circle");
  // and one that turns right (clockwise) three quarters of the way round, to (10, -10) about (20, -10): it starts
  // along +x, swings out to x 30 and down to y -20 before it comes back; going the other way it would never leave
  // x 10..20
  const right = sk.drawn(sk.outline(src.replace("[30 mm, 10 mm]", "[10 mm, -10 mm]").replace("[0 mm, 10 mm]", "[0 mm, -10 mm]")));
  const rarc = right.find(x => x.seg === 1).pts;
  assert.ok(rarc[1][0] > rarc[0][0] && Math.abs(rarc[1][1] - rarc[0][1]) < 0.05 * (rarc[1][0] - rarc[0][0]), "the right turn starts along +x");
  close(Math.max(...rarc.map(p => p[0])), 30, 0.1, "it swings out to x 30");
  close(Math.min(...rarc.map(p => p[1])), -20, 0.1, "and down to y -20");
  for (const p of rarc) close(Math.hypot(p[0] - 20, p[1] + 10), 10, 1e-9, "on its circle");
}

// ---- edits: moving a number, moving a name (all its uses), a locked point, naming
const src = [
  "@cad module m {",
  "    import std.cad as cad;",
  "    const w = 40 mm;   // the plate's width",
  "    const h = 20 mm;",
  "    export const plate = cad.extrude(cad.outline(start: [0 mm, 0 mm], segments: [",
  "        cad.line(to: [w, 0 mm]), cad.line(to: [w, h]), cad.tangent(to: [w / 2, h + 10 mm]), cad.line(to: [0 mm, h])]), 5 mm);",
  "}",
  ""].join("\n");
{
  const o = sk.outline(src);
  const how = o.segments.map(s => s.to.x.how + "/" + s.to.y.how);
  assert.deepStrictEqual(how, ["name/number", "name/name", "locked/locked", "number/name"]);
  // the corner [w, h] dragged to (52.04, 23.96): w and h are rewritten, so [w, 0], [w, h], [0, h] all follow
  let t = sk.apply(src, sk.moves(src, o, [{ ref: { seg: 1, role: "to", axis: "x" }, mm: 52.04 },
                                          { ref: { seg: 1, role: "to", axis: "y" }, mm: 23.96 }]));
  assert.ok(t.includes("    const w = 52 mm;   // the plate's width"), t);
  assert.ok(t.includes("    const h = 24 mm;"), t);
  assert.strictEqual(t.replace("w = 52 mm", "w = 40 mm").replace("h = 24 mm", "h = 20 mm"), src, "nothing else changed");
  // a number moves only itself, in its own unit
  t = sk.apply(src, sk.moves(src, o, [{ ref: { seg: -1, axis: "y" }, mm: -3.04 }]));
  assert.ok(t.includes("start: [0 mm, -3 mm]"), t);
  // a worked-out point gives no edit
  assert.deepStrictEqual(sk.moves(src, o, [{ ref: { seg: 2, role: "to", axis: "x" }, mm: 9 }]), []);
  // naming the two x's at 0: a constant before the statement, both coordinates written as its name
  t = sk.apply(src, sk.naming(src, o, [{ seg: -1, axis: "x" }, { seg: 3, role: "to", axis: "x" }], "left"));
  assert.ok(t.includes("    const left = 0 mm;\n    export const plate"), t);
  assert.ok(t.includes("start: [left, 0 mm]") && t.includes("cad.line(to: [left, h])"), t);
  const again = sk.outline(t);
  assert.strictEqual(again.from.x.how, "name", "the named coordinate is now dragged by name");
  assert.throws(() => sk.naming(src, o, [{ seg: -1, axis: "x" }], "w"), /already a constant named w/);
  assert.throws(() => sk.naming(src, o, [{ seg: -1, axis: "x" }], "2x"), /a name is/);
}

// ---- a drawn outline written out, and read back to the same points
const drawnPts = [[0, 0], [60, 0], [60, 25], [35, 40], [0, 40]];
{
  const text = "module m {\n    const p = " + sk.written_outline(drawnPts, "    ") + ";\n}\n";
  const o = sk.outline(text);
  const back = [[o.from.x.value, o.from.y.value], ...o.segments.map(s => [s.to.x.value, s.to.y.value])];
  assert.deepStrictEqual(back, [...drawnPts, drawnPts[0]]);
  assert.ok(o.segments.every(s => s.kind === "line"));
}

// ---- the editor side, with a stand-in for VS Code: a drag and a name reach the document
(async () => {
  let text = src;
  const posted = [];
  const panel = { webview: { html: "", postMessage: m => posted.push(m), onDidReceiveMessage: f => { panel.recv = f; } } };
  const doc = { uri: "doc", getText: () => text, offsetAt: () => text.indexOf("cad.outline") + 3, positionAt: o => o,
                lineAt: () => ({ text: "    " }), fsPath: "m.vey" };
  doc.uri = { fsPath: "m.vey" };
  const fake = {
    window: { createWebviewPanel: () => panel }, ViewColumn: { Beside: 2 },
    WorkspaceEdit: class { constructor() { this.e = []; } replace(u, r, t) { this.e.push([r.a, r.b, t]); } },
    Range: class { constructor(a, b) { this.a = a; this.b = b; } },
    workspace: { applyEdit: async w => { for (const [a, b, t] of w.e.sort((x, y) => y[0] - x[0])) text = text.slice(0, a) + t + text.slice(b); return true; } },
  };
  const load = Module._load;
  Module._load = function (req, ...rest) { return req === "vscode" ? fake : load.call(this, req, ...rest); };
  const sv = require(path.join(__dirname, "..", "editors", "vscode", "sketchview.js"));
  const s = new sv.Sketch({ document: doc, selection: { active: 0 } }, path.join(__dirname, "..", "editors", "vscode"));
  assert.ok(panel.webview.html.includes("const SK = "), "the page carries the sketch code");
  await panel.recv({ type: "ready" });
  assert.strictEqual(posted[0].type, "model");
  assert.strictEqual(posted[0].outline.segments.length, 4);
  await panel.recv({ type: "move", changes: [{ ref: { seg: 0, role: "to", axis: "x" }, mm: 45 }] });
  assert.ok(text.includes("const w = 45 mm;"), "the drag rewrote w");
  await panel.recv({ type: "name", name: "top", refs: [{ seg: 1, role: "to", axis: "y" }, { seg: 3, role: "to", axis: "y" }] });
  // naming coordinates that already use h gives them a constant of their own, at h's value
  assert.ok(text.includes("    const top = 20 mm;\n    export const plate"), text);
  assert.ok(text.includes("cad.line(to: [w, top])") && text.includes("cad.line(to: [0 mm, top])"), text);
  assert.ok(posted.filter(m => m.type === "model").length >= 3, "the page is sent the outline after each edit");
  if (process.argv[2]) {
    // the outlines as Veyra, extruded, for test_sketch_edit.py to check and evaluate
    const drawnSrc = "@cad module drawn {\n    import std.cad as cad;\n    export const block = cad.extrude(" + sk.written_outline(drawnPts, "    ") + ", 5 mm);\n" +
      "    export const vol = cad.volume(block);\n}\n";
    fs.writeFileSync(process.argv[2], drawnSrc);
    fs.writeFileSync(process.argv[2].replace(/\.vey$/, "_named.vey"), text);
    // the area the sketcher draws for it (its arcs as 48 chords each), for the test to hold against the CAD's
    const segs = sk.drawn(sk.outline(text)), pts = [segs[0].pts[0], ...segs.flatMap(d => d.pts.slice(1))];
    let area = 0;
    for (let i = 0; i < pts.length; i++) { const a = pts[i], b = pts[(i + 1) % pts.length]; area += a[0] * b[1] - b[0] * a[1]; }
    fs.writeFileSync(process.argv[2].replace(/\.vey$/, "_named.area"), String(Math.abs(area) / 2));
  }
  console.log("ok");
})().catch(e => { console.error(e.stack || e); process.exit(1); });
