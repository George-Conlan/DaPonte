// "Da Ponte: Edit Model in 3D" (roadmap item 191a): the model beside its source, with a handle on each dimension.
// Dragging a handle rewrites that number in the file; saving the file (an edit typed by hand) builds the view
// again. The source stays the one truth: the view only ever changes it the way a person typing would.
//
// Where each handle goes is found by building the model with each dimension nudged (dragedit.handle). Those builds
// run in scratch copies of the package (in the system's temp folder), so the real file is only written when a
// dimension is set.

"use strict";

const vscode = require("vscode");
const cp = require("child_process");
const crypto = require("crypto");
const fs = require("fs");
const os = require("os");
const path = require("path");
const drag = require("./dragedit");

const COPIES = 3;                 // nudged builds at once
const MOST = 24;                  // dimensions tried, in source order
const SKIP = new Set(["build", ".git", "node_modules", "dist", "out", "__pycache__", ".daponte"]);
const LIMIT = 300 * 1024 * 1024;  // a package bigger than this is not copied

/** The folder a file's package starts at: the nearest daponte.toml above it, else the file's own folder. */
function packageRoot(file) {
  let dir = path.dirname(file);
  for (;;) {
    if (fs.existsSync(path.join(dir, "daponte.toml"))) return dir;
    const up = path.dirname(dir);
    if (up === dir) return path.dirname(file);
    dir = up;
  }
}

/** Copy a package's files into `to`, skipping build output; only files changed since the last copy are copied. */
function mirror(from, to, budget = { left: LIMIT }) {
  fs.mkdirSync(to, { recursive: true });
  for (const e of fs.readdirSync(from, { withFileTypes: true })) {
    if (SKIP.has(e.name)) continue;
    const a = path.join(from, e.name), b = path.join(to, e.name);
    if (e.isDirectory()) mirror(a, b, budget);
    else if (e.isFile()) {
      const s = fs.statSync(a);
      budget.left -= s.size;
      if (budget.left < 0) throw new Error("the package is too large to copy for the handles (over 300 MB)");
      let fresh = true;
      try { const t = fs.statSync(b); fresh = t.mtimeMs < s.mtimeMs || t.size !== s.size; } catch (_) { /* new */ }
      if (fresh) { fs.copyFileSync(a, b); fs.utimesSync(b, s.atime, s.mtime); }
    }
  }
}

/** Run daponte; resolves {code, out, err}. */
function run(launcher, args, cwd) {
  return new Promise(resolve => {
    const v = launcher();
    const proc = cp.spawn(v.command, [...v.args, ...args], { env: v.env, cwd });
    let out = "", err = "";
    const timer = setTimeout(() => proc.kill(), 10 * 60 * 1000);
    proc.stdout.on("data", d => { out += d; });
    proc.stderr.on("data", d => { err += d; });
    proc.on("error", e => { clearTimeout(timer); resolve({ code: -1, out, err: err + e.message }); });
    proc.on("close", code => { clearTimeout(timer); resolve({ code, out, err }); });
  });
}

/** Build one model's view page: {name, html} or {error}. */
async function view(launcher, file, outDir, name) {
  fs.rmSync(outDir, { recursive: true, force: true });
  const args = ["view", file, "--no-open", "--out", outDir];
  if (name) args.push("--export", name);
  const r = await run(launcher, args, path.dirname(file));
  const page = (r.out.match(/wrote (.+\.view\.html)\s*$/m) || [])[1];
  if (r.code !== 0 || !page || !fs.existsSync(page.trim())) return { error: (r.err + r.out).trim() || "the view was not built" };
  const got = (r.out.match(/^([\w.]+): (?:part|assembly)/m) || [])[1];
  return { name: got || name, html: fs.readFileSync(page.trim(), "utf8") };
}

class Session {
  constructor(doc, launcher, output, extensionPath) {
    this.doc = doc;
    this.launcher = launcher;
    this.output = output;
    this.root = packageRoot(doc.uri.fsPath);
    this.work = path.join(os.tmpdir(), "daponte-drag", crypto.createHash("sha1").update(this.root).digest("hex").slice(0, 12));
    this.page = fs.readFileSync(path.join(extensionPath, "dragpage.js"), "utf8");
    this.name = "";
    this.busy = false;
    this.again = false;
    this.panel = vscode.window.createWebviewPanel("daponteDrag", "3D: " + path.basename(doc.uri.fsPath), vscode.ViewColumn.Beside,
                                                  { enableScripts: true, retainContextWhenHidden: true });
    this.panel.webview.html = `<!doctype html><body style="font:13px system-ui;padding:20px">Building the model…</body>`;
    this.panel.webview.onDidReceiveMessage(m => this.received(m));
  }

  status(text) { this.panel.webview.postMessage({ type: "status", text }); }

  async received(m) {
    if (!m || m.type !== "set") return;
    const d = drag.scan(this.doc.getText()).find(x => x.key === m.key);
    if (!d) { this.status("that dimension is no longer in the file"); return; }
    const edit = new vscode.WorkspaceEdit();
    edit.replace(this.doc.uri, new vscode.Range(this.doc.positionAt(d.start), this.doc.positionAt(d.end)), drag.written(d, m.value));
    await vscode.workspace.applyEdit(edit);
    await this.doc.save();          // saving builds again (onDidSave)
  }

  /** Build the view and its handles; a request while building runs once more after it. */
  async build() {
    if (this.busy) { this.again = true; return; }
    this.busy = true;
    try {
      do { this.again = false; await this.once(); } while (this.again);
    } finally { this.busy = false; }
  }

  async once() {
    const file = this.doc.uri.fsPath, text = this.doc.getText();
    const started = Date.now();
    this.status("building…");
    const base = await view(this.launcher, file, path.join(this.work, "base"), this.name);
    if (base.error) {
      this.output.appendLine(base.error);
      this.status("the model did not build: " + (base.error.split("\n").find(l => /error/i.test(l)) || base.error.split("\n")[0]));
      if (!this.name) this.panel.webview.html = `<!doctype html><body style="font:13px system-ui;padding:20px;white-space:pre-wrap">${escape(base.error)}</body>`;
      return;
    }
    this.name = base.name;
    this.panel.title = "3D: " + base.name;
    const before = drag.triangles(drag.pageParts(base.html));
    const dims = drag.scan(text).slice(0, MOST);
    const rel = path.relative(this.root, file);
    const handles = [], idle = [];
    let next = 0, done = 0;
    const worker = async k => {
      const copy = path.join(this.work, "copy" + k);
      mirror(this.root, copy);
      while (next < dims.length) {
        const d = dims[next++];
        let h = null;
        for (const sign of [1, -1]) {
          const step = sign * drag.nudge(d);
          fs.writeFileSync(path.join(copy, rel), drag.rewritten(text, d, d.value + step));
          const after = await view(this.launcher, path.join(copy, rel), path.join(copy, "build-drag"), this.name);
          if (after.error) continue;                            // nudged too far that way (a fillet too big ...)
          h = drag.handle(before, drag.triangles(drag.pageParts(after.html)), step);
          break;
        }
        fs.writeFileSync(path.join(copy, rel), text);
        if (h) handles.push(Object.assign({ key: d.key, label: d.name, line: d.line, unit: d.unit, value: d.value },
                                          drag.stepOf(d), h));
        else idle.push(d.name);
        this.status(`finding the handles: ${++done} of ${dims.length}`);
      }
    };
    try {
      await Promise.all([...Array(Math.min(COPIES, Math.max(1, dims.length))).keys()].map(worker));
    } catch (e) {
      this.output.appendLine("Da Ponte: " + e.message);
    }
    handles.sort((a, b) => a.line - b.line);
    const data = { handles, idle, note: `built in ${((Date.now() - started) / 1000).toFixed(1)} s; drag an orange knob, or type a value` };
    const inject = `<script>window.DAPONTE_DRAG = ${JSON.stringify(data).replace(/</g, "\\u003c")};</script><script>${this.page}</script></body>`;
    this.panel.webview.html = base.html.replace(/<\/body>(?![\s\S]*<\/body>)/, inject);
  }
}

function escape(s) { return s.replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]); }

/** Register the command; `launcher` runs daponte as the rest of the extension does. */
function register(context, launcher, output) {
  const sessions = new Map();
  context.subscriptions.push(
    vscode.commands.registerCommand("daponte.editModel", async () => {
      if (!vscode.workspace.isTrusted) {
        vscode.window.showInformationMessage("Da Ponte builds the model to show it: trust this folder first (Restricted Mode).");
        return;
      }
      const editor = vscode.window.activeTextEditor;
      if (!editor || editor.document.languageId !== "daponte" || editor.document.isUntitled) {
        vscode.window.showInformationMessage("Open a saved .dp file with a part or assembly first.");
        return;
      }
      const doc = editor.document;
      await doc.save();
      const key = doc.uri.toString();
      let s = sessions.get(key);
      if (s) { s.panel.reveal(); return; }
      s = new Session(doc, launcher, output, context.extensionPath);
      sessions.set(key, s);
      s.panel.onDidDispose(() => sessions.delete(key));
      s.build();
    }),
    vscode.commands.registerCommand("daponte.pullSolidWorks", async () => {
      // dimensions changed in SolidWorks (its global variables) written back into this file: `daponte pull` (191c)
      const editor = vscode.window.activeTextEditor;
      if (!editor || editor.document.languageId !== "daponte" || editor.document.isUntitled) {
        vscode.window.showInformationMessage("Open the saved .dp file the SolidWorks part was built from first.");
        return;
      }
      const doc = editor.document;
      await doc.save();
      const found = solidWorksFiles(packageRoot(doc.uri.fsPath));
      if (found.length === 0) {
        vscode.window.showInformationMessage("No SolidWorks file has been built from this package yet: run daponte build with --format solidworks first.");
        return;
      }
      const pick = found.length === 1 ? found[0] : await vscode.window.showQuickPick(found, { placeHolder: "The SolidWorks part or assembly to pull from" });
      if (!pick) return;
      const r = await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title: "Da Ponte: reading SolidWorks" },
        () => run(launcher, ["pull", pick, "--source", doc.uri.fsPath], path.dirname(doc.uri.fsPath)));
      output.appendLine((r.out + r.err).trim());
      const said = (r.code === 0 ? r.out : r.err + r.out).trim().split(/\r?\n/)[0] || "daponte pull did not run";
      if (r.code === 0) vscode.window.showInformationMessage(said);
      else vscode.window.showErrorMessage(said);
      for (const s of sessions.values()) if (s.doc.uri.toString() === doc.uri.toString()) s.build();
    }),
    vscode.workspace.onDidSaveTextDocument(doc => {
      // an edit typed in the source, or one the view made: the view follows the file
      for (const s of sessions.values()) if (s.doc.uri.toString() === doc.uri.toString() || isInside(doc.uri.fsPath, s.root)) s.build();
    })
  );
}

/** The SolidWorks parts and assemblies `daponte build --format solidworks` wrote under a package (in its
 * NAME_solidworks folders), the newest first. */
function solidWorksFiles(root) {
  const out = [];
  const walk = (dir, depth) => {
    let entries = [];
    try { entries = fs.readdirSync(dir, { withFileTypes: true }); } catch (e) { return; }
    for (const e of entries) {
      const p = path.join(dir, e.name);
      if (e.isDirectory() && depth < 5 && ![".git", "node_modules", "src"].includes(e.name)) walk(p, depth + 1);
      else if (e.isFile() && dir.endsWith("_solidworks") && /\.(sldprt|sldasm)$/i.test(e.name) && !e.name.startsWith("~$")) out.push(p);
    }
  };
  walk(root, 0);
  const time = p => { try { return fs.statSync(p).mtimeMs; } catch (e) { return 0; } };
  // an assembly before its parts, then the newest first
  return out.sort((a, b) => (/\.sldasm$/i.test(b) - /\.sldasm$/i.test(a)) || time(b) - time(a));
}

function isInside(file, root) {
  const r = path.relative(root, file);
  return r && !r.startsWith("..") && !path.isAbsolute(r) && file.endsWith(".dp");
}

module.exports = { register, packageRoot, mirror, view, Session, solidWorksFiles };
