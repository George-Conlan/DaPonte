// Checks for the VS Code extension's drag to edit (editors/vscode/dragedit.js, roadmap item 191a), run by
// tests/test_drag_edit.py. Prints "ok" and exits 0, or names the failure and exits 1.
"use strict";
const assert = require("assert");
const path = require("path");
const d = require(path.join(__dirname, "..", "editors", "vscode", "dragedit.js"));

const close = (a, b, tol, what) => assert.ok(Math.abs(a - b) <= tol, `${what}: ${a} is not ${b} (within ${tol})`);

// ---- the scanner: which numbers are dimensions, and the text each edit replaces
{
  const src = [
    "module m {",
    "    export const length = 180 mm ± 0.15 mm;   // a toleranced length",
    "    const w2: Length = -3.5 mm;",
    "    // const commented = 9 mm;",
    "    const label = \"a: 3 mm\";",
    "    const count = 4;",
    "    const spin = 30 deg;",
    "    const part = cad.hole(cad.box(size: [length, 1_0 mm, 8 mm]), x: 12.5 mm, y: 0 mm, diameter: 6 mm);",
    "    const other = cad.hole(part, x: 1 in, y: 0 mm, diameter: 6 mm);",
    "}",
  ].join("\n");
  const found = d.scan(src);
  assert.deepStrictEqual(found.map(x => x.key),
    ["length#1", "w2#1", "spin#1", "hole x#1", "hole y#1", "hole diameter#1", "hole x#2", "hole y#2", "hole diameter#2"]);
  const w2 = found.find(x => x.key === "w2#1");
  assert.strictEqual(src.slice(w2.start, w2.end), "-3.5");
  assert.strictEqual(w2.value, -3.5);
  assert.strictEqual(found.find(x => x.key === "spin#1").kind, "angle");
  assert.strictEqual(found.find(x => x.key === "hole x#2").unit, "in");
  // an edit replaces only that number: the tolerance, comments and the rest stay as written
  const len = found[0];
  const edited = d.rewritten(src, len, 200.04);
  assert.ok(edited.includes("export const length = 200 mm ± 0.15 mm;   // a toleranced length"));
  assert.strictEqual(edited.replace("200 mm ±", "180 mm ±"), src);
}

// ---- values written as a person would type them
{
  const mm = { value: 30, unit: "mm", kind: "length" };
  assert.strictEqual(d.written(mm, 31.26), "31.3");
  assert.strictEqual(d.written(mm, 62.3), "62.5");          // 0.5 mm steps from 50 mm
  assert.strictEqual(d.written(mm, -0.01), "0");
  assert.strictEqual(d.written({ value: 10, unit: "deg", kind: "angle" }, 10.3), "10.5");
  assert.strictEqual(d.written({ value: 1, unit: "rad", kind: "angle" }, 0.5013), "0.5");
  assert.strictEqual(d.written({ value: 1, unit: "m", kind: "length" }, 0.12345), "0.1235");
}

// ---- closest point on a triangle, against brute force over a fine grid of the triangle
{
  const t = [0, 0, 0, 10, 0, 0, 0, 10, 0];
  for (const p of [[3, 3, 5], [-4, -2, 1], [12, 1, 0], [6, 6, -2], [-1, 14, 3], [5, -3, 0]]) {
    const q = d.closest(p[0], p[1], p[2], t, 0);
    let best = Infinity;
    for (let i = 0; i <= 400; i++) for (let j = 0; i + j <= 400; j++) {
      const x = i / 40, y = j / 40;
      best = Math.min(best, Math.hypot(p[0] - x, p[1] - y, p[2]));
    }
    close(Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]), best, 0.02, "closest point to " + p);
  }
}

// ---- handles, on meshes made here: a box and a cylinder whose dimensions are known
function box(sx, sy, sz) {     // centred, 12 triangles
  const x = sx / 2, y = sy / 2, z = sz / 2;
  const v = [[-x, -y, -z], [x, -y, -z], [x, y, -z], [-x, y, -z], [-x, -y, z], [x, -y, z], [x, y, z], [-x, y, z]];
  const f = [[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]];
  return Float64Array.from(f.flatMap(t => t.flatMap(i => v[i])));
}
function cylinder(r, h, n = 96) {  // axis z, side and caps
  const out = [];
  for (let i = 0; i < n; i++) {
    const a = 2 * Math.PI * i / n, b = 2 * Math.PI * (i + 1) / n;
    const p = [r * Math.cos(a), r * Math.sin(a)], q = [r * Math.cos(b), r * Math.sin(b)];
    out.push(p[0], p[1], 0, q[0], q[1], 0, q[0], q[1], h, p[0], p[1], 0, q[0], q[1], h, p[0], p[1], h);
    out.push(0, 0, 0, q[0], q[1], 0, p[0], p[1], 0, 0, 0, h, p[0], p[1], h, q[0], q[1], h);
  }
  return Float64Array.from(out);
}
{
  // width 30 -> 31: the faces at y = +-15 move 0.5 mm each; the handle is on one of them, at its middle
  const h = d.handle(box(200, 30, 8), box(200, 31, 8), 1);
  assert.ok(h, "the width moves the box");
  close(Math.abs(h.anchor[1]), 15, 1e-6, "width handle on a side face");
  close(Math.abs(h.anchor[0]), 0, 15, "width handle near the face's middle");
  close(Math.abs(h.dir[1]), 1, 1e-6, "width handle points across");
  assert.ok(Math.sign(h.dir[1]) === Math.sign(h.anchor[1]), "dragging outward widens");
  close(h.rate, 0.5, 1e-6, "each face moves half the change");
  // the same change found by nudging down instead: the same handle direction for a bigger value
  const down = d.handle(box(200, 30, 8), box(200, 29, 8), -1);
  close(down.rate, 0.5, 1e-6, "rate nudged down");
  assert.ok(Math.sign(down.dir[1]) === Math.sign(down.anchor[1]), "nudged down: dragging outward still widens");
  // a cylinder's diameter: the wall moves out by half the change, the handle on the wall, pointing out
  const c = d.handle(cylinder(6, 10), cylinder(6.5, 10), 1);
  close(Math.hypot(c.anchor[0], c.anchor[1]), 6, 0.05, "diameter handle on the wall");
  close(c.rate, 0.5, 0.02, "the wall moves half the diameter's change");
  close((c.anchor[0] * c.dir[0] + c.anchor[1] * c.dir[1]) / 6, 1, 0.05, "pointing out of the wall");
  // a change that moves nothing, or less than the meshes' own error, gives no handle
  assert.strictEqual(d.handle(box(200, 30, 8), box(200, 30, 8), 1), null, "nothing moved");
  assert.strictEqual(d.handle(box(200, 30, 8), box(200, 30.04, 8), 1), null, "moved less than the tolerance");
}

// ---- a view page's data read back
{
  const pos = Buffer.from(new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]).buffer).toString("base64");
  const page = `<html><script>\nconst D = ${JSON.stringify({ parts: [{ name: "p", pos }] })};\nconst cv = 1;\n</script></html>`;
  const parts = d.pageParts(page);
  assert.deepStrictEqual(Array.from(parts[0].pos), [0, 0, 0, 1, 0, 0, 0, 1, 0]);
  assert.throws(() => d.pageParts("<html></html>"), /not a Da Ponte view page/);
}

console.log("ok");
