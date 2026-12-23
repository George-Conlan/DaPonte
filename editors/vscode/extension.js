// Da Ponte for VS Code: a small Language Server Protocol client for `daponte lsp`.
// Diagnostics, hover (types, units, tolerance, provenance, docs), go to definition and completion.
// Plain CommonJS, no build step and no npm dependencies.

const vscode = require("vscode");
const cp = require("child_process");
const fs = require("fs");
const path = require("path");

let server = null;
let diagnostics;
let output;
let nextId = 1;
const pending = new Map();
const timers = new Map();
let buffer = Buffer.alloc(0);
let warnedMissing = false;
let bundled = null; // Da Ponte shipped inside the extension: server/daponte(.exe), with its stdlib, runtime and workers

function activate(context) {
  bundled = path.join(context.extensionPath, "server");
  diagnostics = vscode.languages.createDiagnosticCollection("daponte");
  output = vscode.window.createOutputChannel("Da Ponte");
  context.subscriptions.push(diagnostics, output);
  const selector = { language: "daponte" };
  context.subscriptions.push(
    vscode.workspace.onDidOpenTextDocument(doc => sync(doc, "textDocument/didOpen", 0)),
    vscode.workspace.onDidSaveTextDocument(doc => sync(doc, "textDocument/didSave", 0)),
    vscode.workspace.onDidChangeTextDocument(e => {
      if (config().get("checkOnType")) sync(e.document, "textDocument/didChange", 400);
    }),
    vscode.workspace.onDidCloseTextDocument(doc => {
      if (!isDaPonte(doc)) return;
      notify("textDocument/didClose", { textDocument: { uri: doc.uri.toString() } });
      diagnostics.delete(doc.uri);
    }),
    vscode.languages.registerHoverProvider(selector, { provideHover }),
    vscode.languages.registerDefinitionProvider(selector, { provideDefinition }),
    vscode.languages.registerCompletionItemProvider(selector, { provideCompletionItems }, "."),
    vscode.languages.registerReferenceProvider(selector, { provideReferences }),
    vscode.languages.registerCodeLensProvider(selector, { provideCodeLenses }),
    vscode.commands.registerCommand("daponte.showImpact", showImpact),
    vscode.commands.registerCommand("daponte.eval", () => runInOutput("eval")),
    vscode.commands.registerCommand("daponte.check", () => runInOutput("check")),
    vscode.commands.registerCommand("daponte.test", () => runInOutput("test")),
    // the step-through debugger (roadmap item 175): `python -m daponte debug` speaks the Debug Adapter Protocol
    vscode.debug.registerDebugAdapterDescriptorFactory("daponte", {
      createDebugAdapterDescriptor: () => {
        const v = launcher();
        return new vscode.DebugAdapterExecutable(v.command, [...v.args, "debug"], { env: v.env });
      }
    }),
    vscode.debug.registerDebugConfigurationProvider("daponte", {
      resolveDebugConfiguration: (folder, cfg) => {
        if (!cfg.type) {
          const doc = vscode.window.activeTextEditor && vscode.window.activeTextEditor.document;
          if (!doc || !isDaPonte(doc)) return undefined;
          return { type: "daponte", request: "launch", name: "Debug Da Ponte file", program: doc.uri.fsPath };
        }
        return cfg;
      }
    }),
    vscode.commands.registerCommand("daponte.restartServer", () => {
      stopServer();
      startServer();
      vscode.workspace.textDocuments.forEach(doc => sync(doc, "textDocument/didOpen", 0));
    }),
    { dispose: () => { if (compilerWatcher) compilerWatcher.dispose(); clearTimeout(restartTimer); } }
  );
  // the model beside its source, with a handle on each dimension (roadmap item 191a)
  require("./editview").register(context, launcher, output);
  // a 2D sketcher for the cad.outline(...) at the cursor (roadmap item 191b)
  require("./sketchview").register(context);
  // a CAD file (a part or an assembly) into Da Ponte code, from the Explorer or the command palette (191j)
  require("./importcad").register(context, launcher, output);
  // Restricted Mode: highlighting and the file icon still work (they need no code); the server runs a program,
  // possibly from this folder's src/daponte, so it waits until the folder is trusted.
  if (vscode.workspace.isTrusted) begin();
  else {
    context.subscriptions.push(vscode.workspace.onDidGrantWorkspaceTrust(begin));
    vscode.window.showInformationMessage(
      "Da Ponte: this folder is in Restricted Mode, so Da Ponte code is highlighted but not checked. Trust the folder to see errors.",
      "Manage Workspace Trust"
    ).then(choice => { if (choice) vscode.commands.executeCommand("workbench.trust.manage"); });
  }
}

function begin() {
  if (server) return;
  startServer();
  vscode.workspace.textDocuments.forEach(doc => sync(doc, "textDocument/didOpen", 0));
  watchCompiler();
}

// The server loads the compiler once. When the compiler's own source changes (working on Da Ponte itself, or a
// git pull), restart it, so files are not checked by the compiler as it was when the server started.
let compilerWatcher = null;
let restartTimer = null;
function watchCompiler() {
  const root = compilerRoot();
  if (compilerWatcher || !root) return;
  compilerWatcher = vscode.workspace.createFileSystemWatcher(
    new vscode.RelativePattern(vscode.Uri.file(root), "daponte/**/*.py"));
  const later = () => {
    clearTimeout(restartTimer);
    restartTimer = setTimeout(() => {
      output.appendLine("Da Ponte: the compiler changed; restarting the language server.");
      stopServer();
      startServer();
      vscode.workspace.textDocuments.forEach(doc => sync(doc, "textDocument/didOpen", 0));
    }, 1500);
  };
  compilerWatcher.onDidChange(later);
  compilerWatcher.onDidCreate(later);
  compilerWatcher.onDidDelete(later);
}

function deactivate() {
  stopServer();
}

function config() {
  return vscode.workspace.getConfiguration("daponte");
}

function isDaPonte(doc) {
  return doc.languageId === "daponte" && (doc.uri.scheme === "file" || doc.isUntitled);
}

// ---------------------------------------------------------------- the server process

// Find the folder holding the daponte package: the setting, then walk up from the workspace for src/daponte.
function compilerRoot() {
  const configured = config().get("compilerPath");
  if (configured) return configured;
  const folders = (vscode.workspace.workspaceFolders || []).map(f => f.uri.fsPath);
  const active = vscode.window.activeTextEditor?.document.uri.fsPath;
  for (let dir of [...folders, active && path.dirname(active)].filter(Boolean)) {
    while (dir) {
      const candidate = path.join(dir, "src");
      if (fs.existsSync(path.join(candidate, "daponte", "__init__.py"))) return candidate;
      const parent = path.dirname(dir);
      if (parent === dir) break;
      dir = parent;
    }
  }
  return null;
}

// How to start Da Ponte: the `daponte.path` setting; inside the Da Ponte repository (or with daponte.compilerPath), its own
// compiler through Python, for working on Da Ponte itself; else the Da Ponte bundled with this extension; else `daponte` on
// the PATH. Da Ponte itself needs no Python: only working on its compiler does.
function launcher() {
  const exe = process.platform === "win32" ? "daponte.exe" : "daponte";
  const given = config().get("path");
  if (given) return { command: given, args: [], env: process.env, python: false };
  const root = compilerRoot();
  if (root) {
    const env = Object.assign({}, process.env, { PYTHONIOENCODING: "utf-8" });
    env.PYTHONPATH = root + (env.PYTHONPATH ? path.delimiter + env.PYTHONPATH : "");
    return { command: config().get("pythonPath") || "python", args: ["-m", "daponte"], env, python: true };
  }
  if (bundled && fs.existsSync(path.join(bundled, exe))) return { command: path.join(bundled, exe), args: [], env: process.env, python: false };
  return { command: "daponte", args: [], env: process.env, python: false };
}

function startServer() {
  buffer = Buffer.alloc(0);
  const v = launcher();
  const proc = cp.spawn(v.command, [...v.args, "lsp"], { env: v.env });
  server = proc;
  // Each handler answers for its own process only: a server stopped for a restart exits after its replacement
  // has started, and must neither forget the new server (which would then never be stopped, one more process
  // left running at every restart) nor feed its last output into the new server's messages.
  proc.on("error", err => { if (server === proc) reportMissing(err.message); });
  proc.stderr.on("data", d => {
    const text = d.toString();
    if (text.includes("No module named daponte")) reportMissing(text);
    else output.append(text);
  });
  proc.stdout.on("data", d => { if (server === proc) onData(d); });
  proc.on("exit", () => { if (server === proc) server = null; });
  request("initialize", { processId: process.pid, rootUri: null, capabilities: {} });
  notify("initialized", {});
}

function stopServer() {
  if (!server) return;
  try {
    request("shutdown", null);
    notify("exit", null);
    server.stdin.end();
  } catch (e) { /* already gone */ }
  const old = server;
  setTimeout(() => { try { old.kill(); } catch (e) { /* gone */ } }, 500);
  server = null;
}

function send(msg) {
  if (!server) return;
  const body = Buffer.from(JSON.stringify(msg), "utf8");
  server.stdin.write(`Content-Length: ${body.length}\r\n\r\n`);
  server.stdin.write(body);
}

function notify(method, params) {
  send({ jsonrpc: "2.0", method, params });
}

function request(method, params) {
  if (!server) return Promise.resolve(null);
  const id = nextId++;
  send({ jsonrpc: "2.0", id, method, params });
  return new Promise(resolve => {
    pending.set(id, resolve);
    setTimeout(() => { if (pending.delete(id)) resolve(null); }, 15000);
  });
}

function requestWithError(method, params) {
  if (!server) return Promise.resolve({ error: { message: "the language server is not running (is this folder trusted?)" } });
  const id = nextId++;
  send({ jsonrpc: "2.0", id, method, params });
  return new Promise(resolve => {
    pending.set(id, msg => resolve(msg));
    pending.get(id).raw = true;
    setTimeout(() => { if (pending.delete(id)) resolve({ error: { message: "the language server did not answer" } }); }, 60000);
  });
}

function onData(chunk) {
  buffer = Buffer.concat([buffer, chunk]);
  for (;;) {
    const headerEnd = buffer.indexOf("\r\n\r\n");
    if (headerEnd < 0) return;
    const match = /Content-Length:\s*(\d+)/i.exec(buffer.slice(0, headerEnd).toString("ascii"));
    if (!match) { buffer = buffer.slice(headerEnd + 4); continue; }
    const length = parseInt(match[1], 10);
    if (buffer.length < headerEnd + 4 + length) return;
    const msg = JSON.parse(buffer.slice(headerEnd + 4, headerEnd + 4 + length).toString("utf8"));
    buffer = buffer.slice(headerEnd + 4 + length);
    handle(msg);
  }
}

function handle(msg) {
  if (msg.id !== undefined && pending.has(msg.id)) {
    const resolve = pending.get(msg.id);
    pending.delete(msg.id);
    if (resolve.raw) resolve(msg);
    else resolve(msg.error ? null : msg.result);
  } else if (msg.method === "textDocument/publishDiagnostics") {
    const uri = vscode.Uri.parse(msg.params.uri);
    diagnostics.set(uri, msg.params.diagnostics.map(toDiagnostic));
  }
}

// ---------------------------------------------------------------- documents and features

function sync(doc, method, delay) {
  if (!isDaPonte(doc)) return;
  const key = doc.uri.toString();
  clearTimeout(timers.get(key));
  timers.set(key, setTimeout(() => {
    const textDocument = { uri: key, languageId: "daponte", version: doc.version, text: doc.getText() };
    if (method === "textDocument/didChange") {
      notify(method, { textDocument: { uri: key, version: doc.version }, contentChanges: [{ text: doc.getText() }] });
    } else if (method === "textDocument/didSave") {
      notify(method, { textDocument: { uri: key }, text: doc.getText() });
    } else {
      notify(method, { textDocument });
    }
  }, delay));
}

function position(doc, pos) {
  return { textDocument: { uri: doc.uri.toString() }, position: { line: pos.line, character: pos.character } };
}

function toRange(r) {
  return new vscode.Range(r.start.line, r.start.character, r.end.line, r.end.character);
}

function toDiagnostic(d) {
  const severity = [null, vscode.DiagnosticSeverity.Error, vscode.DiagnosticSeverity.Warning,
    vscode.DiagnosticSeverity.Information][d.severity] ?? vscode.DiagnosticSeverity.Error;
  const range = toRange(d.range);
  const diag = new vscode.Diagnostic(range.isEmpty ? new vscode.Range(range.start, range.start.translate(0, 1)) : range,
    d.message, severity);
  diag.code = d.code;
  diag.source = "daponte";
  return diag;
}

async function provideHover(doc, pos) {
  const r = await request("textDocument/hover", position(doc, pos));
  if (!r) return null;
  return new vscode.Hover(new vscode.MarkdownString(r.contents.value), r.range ? toRange(r.range) : undefined);
}

async function provideDefinition(doc, pos) {
  const r = await request("textDocument/definition", position(doc, pos));
  if (!r) return null;
  return new vscode.Location(vscode.Uri.parse(r.uri), toRange(r.range));
}

async function provideCompletionItems(doc, pos) {
  const r = await request("textDocument/completion", position(doc, pos));
  if (!r) return [];
  return r.map(i => {
    const item = new vscode.CompletionItem(i.label, (i.kind || 1) - 1);
    if (i.detail) item.detail = i.detail;
    return item;
  });
}

async function provideReferences(doc, pos, context) {
  const params = position(doc, pos);
  params.context = { includeDeclaration: context.includeDeclaration };
  const r = await request("textDocument/references", params);
  return (r || []).map(l => new vscode.Location(vscode.Uri.parse(l.uri), toRange(l.range)));
}

async function provideCodeLenses(doc) {
  const r = await request("textDocument/codeLens", { textDocument: { uri: doc.uri.toString() } });
  return (r || []).map(l => new vscode.CodeLens(toRange(l.range), l.command));
}

// Impact of a constant: from a code lens (uri, name) or the cursor; optionally with a proposed new value.
async function showImpact(uri, name) {
  const editor = vscode.window.activeTextEditor;
  const params = {};
  if (uri && name) {
    params.textDocument = { uri };
    params.name = name;
  } else if (editor && editor.document.languageId === "daponte") {
    Object.assign(params, position(editor.document, editor.selection.active));
  } else {
    vscode.window.showInformationMessage("Put the cursor on a Da Ponte constant first.");
    return;
  }
  const to = await vscode.window.showInputBox({
    prompt: `New value for ${name || "this constant"} (leave empty to list what depends on it)`,
    placeHolder: "e.g. 220 mm ± 0.15 mm"
  });
  if (to === undefined) return;
  if (to.trim()) params.to = to.trim();
  const r = await requestWithError("daponte/impact", params);
  if (r.error) {
    vscode.window.showWarningMessage(`Da Ponte impact: ${r.error.message}`);
    return;
  }
  const report = r.result;
  const icon = { part: "$(package)", robot: "$(hubot)", job: "$(tools)" };
  const items = report.affected.map(e => {
    let detail = e.type || e.kind;
    if (e.status === "changed") detail = `${e.before} → ${e.after}`;
    else if (e.status === "fails") detail = `now fails: ${e.diagnostic.code}: ${e.diagnostic.message}`;
    else if (e.status === "not_evaluated") detail = "not evaluated: something it depends on now fails";
    else if (e.status === "unchanged") detail = `unchanged: ${e.before}`;
    return { label: `${icon[e.artifact] || "$(symbol-constant)"} ${e.name}`, description: e.status || "", detail, entry: e };
  });
  const a = report.artifacts;
  const pick = await vscode.window.showQuickPick(items, {
    title: `${report.target.name}: ${a.parts.length} parts, ${a.robots.length} robots, ${a.jobs.length} jobs affected`,
    matchOnDetail: true
  });
  if (!pick) return;
  const loc = pick.entry.location;
  const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(loc.file));
  const at = new vscode.Position(loc.line - 1, loc.column - 1);
  await vscode.window.showTextDocument(doc, { selection: new vscode.Range(at, at) });
}

// ---------------------------------------------------------------- commands

function reportMissing(detail) {
  if (warnedMissing) return;
  warnedMissing = true;
  output.appendLine(detail);
  vscode.window.showWarningMessage(
    "Da Ponte: could not start daponte. Install Da Ponte (github.com/George-Conlan/DaPonte/releases) and put it on your PATH, or set 'daponte.path' to the daponte program.",
    "Open Settings"
  ).then(choice => {
    if (choice) vscode.commands.executeCommand("workbench.action.openSettings", "daponte");
  });
}

async function runInOutput(command) {
  if (!vscode.workspace.isTrusted) {
    vscode.window.showInformationMessage("Da Ponte runs its compiler to check code: trust this folder first (Restricted Mode).");
    return;
  }
  const editor = vscode.window.activeTextEditor;
  if (!editor || editor.document.languageId !== "daponte") {
    vscode.window.showInformationMessage("Open a .dp file first.");
    return;
  }
  const doc = editor.document;
  if (doc.isUntitled) {
    vscode.window.showInformationMessage("Save the file first.");
    return;
  }
  await doc.save();
  output.clear();
  output.show(true);
  output.appendLine(`> daponte ${command} ${path.basename(doc.uri.fsPath)}\n`);
  const v = launcher();
  const proc = cp.spawn(v.command, [...v.args, command, doc.uri.fsPath], { env: v.env, cwd: path.dirname(doc.uri.fsPath) });
  proc.stdout.on("data", d => output.append(d.toString()));
  proc.stderr.on("data", d => output.append(d.toString()));
  proc.on("error", err => reportMissing(err.message));
}

module.exports = { activate, deactivate };
