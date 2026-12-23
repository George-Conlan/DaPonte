// The editor side of drag to edit (editors/vscode/editview.js, roadmap item 191a) on a real model, with a
// stand-in for VS Code: run by tests/test_drag_edit.py with the forearm example copied to a scratch folder.
// argv: the copied forearm.dp, then the command that runs daponte (JSON: {command, args, env}).
"use strict";
const assert = require("assert");
const Module = require("module");
const fs = require("fs");
const path = require("path");
const [file, how] = process.argv.slice(2);
const run = JSON.parse(how);
let text = fs.readFileSync(file, "utf8");
const posted = [];
const panel = { webview: { html: "", postMessage: m => posted.push(m), onDidReceiveMessage: f => { panel.recv = f; } },
                title: "", reveal() {}, onDidDispose() {} };
const fake = {
  window: { createWebviewPanel: () => panel, showInformationMessage() {} },
  ViewColumn: { Beside: 2 },
  WorkspaceEdit: class { replace(u, r, t) { this.r = r; this.t = t; } },
  Range: class { constructor(a, b) { this.a = a; this.b = b; } },
  workspace: { applyEdit: async e => { text = text.slice(0, e.r.a) + e.t + text.slice(e.r.b); return true; } },
  commands: { registerCommand() {} },
};
const load = Module._load;
Module._load = function (req, ...rest) { return req === "vscode" ? fake : load.call(this, req, ...rest); };
const ext = path.join(__dirname, "..", "editors", "vscode");
const ev = require(path.join(ext, "editview.js"));
const doc = { uri: { fsPath: file, toString: () => file }, getText: () => text, positionAt: o => o,
              save: async () => { fs.writeFileSync(file, text); } };
const launcher = () => ({ command: run.command, args: run.args, env: Object.assign({}, process.env, run.env) });
const shown = () => JSON.parse(panel.webview.html.match(/window\.DAPONTE_DRAG = (.*?);<\/script>/)[1]);

(async () => {
  const s = new ev.Session(doc, launcher, { appendLine: m => console.error(m) }, ext);
  await s.build();
  assert.ok(panel.webview.html.includes("const D = "), "the page shows the model");
  let g = shown();
  const keys = g.handles.map(h => h.key);
  for (const k of ["length#1", "width#1", "thickness#1", "bore#1", "fillet_edges radius#1", "hole y#1", "hole y#2"])
    assert.ok(keys.includes(k), "a handle for " + k + " (have " + keys.join(", ") + ")");
  const w = g.handles.find(h => h.key === "width#1");
  assert.ok(Math.abs(Math.abs(w.anchor[1]) - 15) < 0.01 && Math.abs(Math.abs(w.dir[1]) - 1) < 1e-3, "width: on a side face, across");
  assert.ok(Math.abs(w.rate - 0.5) < 0.01, "width: each side moves half");
  const t = g.handles.find(h => h.key === "thickness#1");
  assert.ok(Math.abs(Math.abs(t.anchor[2]) - 4) < 0.01 && Math.abs(t.rate - 0.5) < 0.01, "thickness: on a face, half");
  const y = g.handles.find(h => h.key === "hole y#1");
  assert.ok(Math.abs(y.rate - 1) < 0.02 && Math.abs(Math.abs(y.dir[1]) - 1) < 0.01, "a hole's y moves the hole as much");
  // the drag: width to 34 mm, written into the file and the model built again
  await panel.recv({ type: "set", key: "width#1", value: 34.04 });
  await s.build();
  assert.ok(/export const width\s+= 34 mm;/.test(fs.readFileSync(file, "utf8")), "the file says 34 mm");
  g = shown();
  const w2 = g.handles.find(h => h.key === "width#1");
  assert.ok(Math.abs(Math.abs(w2.anchor[1]) - 17) < 0.01, "the handle follows the face to 17 mm");
  // nothing else in the file changed
  const before = fs.readFileSync(path.join(path.dirname(file), "forearm.orig"), "utf8");
  assert.strictEqual(fs.readFileSync(file, "utf8").replace("= 34 mm;", "= 30 mm;"), before);
  console.log("ok");
})().catch(e => { console.error(e.stack || e); process.exit(1); });
