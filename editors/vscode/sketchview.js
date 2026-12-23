// "Da Ponte: Sketch Outline" (roadmap item 191b): a 2D sketcher beside the source for the `cad.outline(...)` at the
// cursor. Drawing edits the source; editing the source redraws the sketch. The source stays the one truth.

"use strict";

const vscode = require("vscode");
const fs = require("fs");
const path = require("path");
const sk = require("./sketchedit");

/** sketchedit.js (and dragedit.js, which it uses) wrapped to run in the page, as SK. */
function bundle(dir) {
  const wrap = (file, name) => `__m[${JSON.stringify(name)}] = (function(){ const module = { exports: {} };
(function (module, exports, require) {\n${fs.readFileSync(path.join(dir, file), "utf8")}\n})(module, module.exports, n => __m[n]);
return module.exports; })();`;
  return `const __m = {};\n${wrap("dragedit.js", "./dragedit")}\n${wrap("sketchedit.js", "./sketchedit")}\nconst SK = __m["./sketchedit"];`;
}

function page(dir) {
  return `<!doctype html><html><head><meta charset="utf-8"><style>
  html, body { margin: 0; height: 100%; overflow: hidden; font: 12px system-ui, sans-serif;
               background: var(--vscode-editor-background, #fff); color: var(--vscode-editor-foreground, #222) }
  #bar { position: fixed; top: 0; left: 0; right: 0; display: flex; gap: 6px; align-items: center; padding: 6px 8px;
         background: var(--vscode-sideBar-background, #f3f3f3); border-bottom: 1px solid var(--vscode-panel-border, #ccc); z-index: 2 }
  #bar button { font: inherit; padding: 3px 8px; background: var(--vscode-button-secondaryBackground, #ddd);
                color: var(--vscode-button-secondaryForeground, #222); border: 0; border-radius: 3px; cursor: pointer }
  #bar button.on { background: var(--vscode-button-background, #2f7de1); color: var(--vscode-button-foreground, #fff) }
  #bar input { font: inherit; width: 90px; background: var(--vscode-input-background, #fff); color: var(--vscode-input-foreground, #222);
               border: 1px solid var(--vscode-input-border, #888); padding: 2px 4px }
  #sk { position: fixed; top: 34px; left: 0; right: 0; bottom: 24px; width: 100%; height: calc(100% - 58px); cursor: crosshair }
  #foot { position: fixed; bottom: 0; left: 0; right: 0; height: 24px; display: flex; gap: 14px; align-items: center;
          padding: 0 8px; opacity: .85; border-top: 1px solid var(--vscode-panel-border, #ccc) }
  #st { flex: 1; color: var(--vscode-textLink-foreground, #2f6fbf) }
  .g { stroke: rgba(128,128,128,.12) } .g5 { stroke: rgba(128,128,128,.28) } .axis { stroke: rgba(128,128,128,.6) }
  .seg { fill: none; stroke: var(--vscode-editor-foreground, #222); stroke-width: 2 }
  .pt { stroke: var(--vscode-editor-background, #fff); stroke-width: 2; cursor: grab }
  .pt.both { fill: #2f7de1 } .pt.one { fill: #f7a01d } .pt.locked { fill: #888; cursor: help } .pt.via { opacity: .85 }
  .pt.on { stroke: #e14d2a; stroke-width: 3 }
  .new { fill: none; stroke: #2fa36b; stroke-width: 2; stroke-dasharray: 5 4 } .newpt { fill: #2fa36b }
  #tip { position: fixed; display: none; pointer-events: none; padding: 4px 6px; border-radius: 4px; z-index: 3;
         background: var(--vscode-editorHoverWidget-background, #fff); border: 1px solid var(--vscode-editorHoverWidget-border, #bbb) }
  .key span { display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin: 0 3px 0 8px; vertical-align: -1px }
</style></head><body>
<div id="bar"><button id="fit">Fit</button><button id="new">New outline</button>
  <span style="margin-left:10px">Name</span><input id="nm" placeholder="e.g. width"><button id="namex">Name x</button><button id="namey">Name y</button>
  <span class="key"><span style="background:#2f7de1"></span>moves<span style="background:#f7a01d"></span>one way<span style="background:#888"></span>worked out</span></div>
<svg id="sk"></svg><div id="tip"></div>
<div id="foot"><span id="st">reading the outline…</span><span id="at"></span><span id="scale"></span></div>
<script>${bundle(dir)}</script><script>${fs.readFileSync(path.join(dir, "sketchpage.js"), "utf8")}</script>
</body></html>`;
}

class Sketch {
  constructor(editor, dir) {
    this.doc = editor.document;
    this.at = this.doc.offsetAt(editor.selection.active);
    const o = sk.outline(this.doc.getText(), this.at);
    this.which = o ? this.ordinal(o.start) : -1;      // which outline in the file, so edits above it do not lose it
    this.panel = vscode.window.createWebviewPanel("daponteSketch", "Sketch: " + path.basename(this.doc.uri.fsPath),
                                                  vscode.ViewColumn.Beside, { enableScripts: true, retainContextWhenHidden: true });
    this.panel.webview.html = page(dir);
    this.panel.webview.onDidReceiveMessage(m => this.received(m).catch(e => this.say(e.message)));
  }

  ordinal(start) {
    const t = this.doc.getText();
    let n = 0, at = -1;
    while ((at = t.indexOf("cad.outline", at + 1)) >= 0 && at < start) n++;
    return n;
  }

  /** The outline this sketch shows, read from the source as it is now. */
  current() {
    if (this.which < 0) return null;
    const t = this.doc.getText();
    let at = -1;
    for (let n = 0; n <= this.which; n++) { at = t.indexOf("cad.outline", at + 1); if (at < 0) return null; }
    return sk.outline(t, at + 1);
  }

  say(text) { this.panel.webview.postMessage({ type: "status", text }); }

  send(note) {
    const o = this.current();
    if (o) delete o.consts;
    this.panel.webview.postMessage({ type: "model", outline: o, note });
  }

  async edit(edits) {
    const w = new vscode.WorkspaceEdit();
    for (const e of edits) w.replace(this.doc.uri, new vscode.Range(this.doc.positionAt(e.start), this.doc.positionAt(e.end)), e.text);
    if (!await vscode.workspace.applyEdit(w)) throw new Error("the source could not be changed");
  }

  async received(m) {
    const text = this.doc.getText();
    if (m.type === "ready") { this.send(); return; }
    if (m.type === "move") {
      const o = this.current();
      if (!o) throw new Error("the outline is no longer in the file");
      const edits = sk.moves(text, o, m.changes);
      if (!edits.length) { this.send("those coordinates are worked out from other values"); return; }
      await this.edit(edits);
      this.send("written; save the file to rebuild the model");
    } else if (m.type === "name") {
      const o = this.current();
      if (!o) throw new Error("the outline is no longer in the file");
      await this.edit(sk.naming(text, o, m.refs, m.name));
      this.send(`${m.name} is one value now: drag any of its points, or change it in the source`);
    } else if (m.type === "insert") {
      const pos = this.doc.positionAt(this.at);
      const indent = this.doc.lineAt(pos.line).text.match(/^\s*/)[0];
      await this.edit([{ start: this.at, end: this.at, text: sk.written_outline(m.points, indent) }]);
      const o = sk.outline(this.doc.getText(), this.at + 1);
      this.which = o ? this.ordinal(o.start) : -1;
      this.send("the outline is in the source at the cursor: use it in cad.extrude(...) or cad.revolve(...)");
    }
  }
}

function register(context) {
  const open = new Set();
  context.subscriptions.push(
    vscode.commands.registerCommand("daponte.sketch", () => {
      const editor = vscode.window.activeTextEditor;
      if (!editor || editor.document.languageId !== "daponte") {
        vscode.window.showInformationMessage("Open a .dp file and put the cursor in a cad.outline(...), or where a new one should go.");
        return;
      }
      const s = new Sketch(editor, context.extensionPath);
      open.add(s);
      s.panel.onDidDispose(() => open.delete(s));
    }),
    vscode.workspace.onDidChangeTextDocument(e => {
      // the source changed (by hand or by the sketch): the sketch follows
      for (const s of open) if (s.doc === e.document) s.send();
    })
  );
}

module.exports = { register, Sketch, page, bundle };
