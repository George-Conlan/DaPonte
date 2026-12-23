// The editor side of `daponte pull` (editors/vscode/editview.js, command daponte.pullSolidWorks, roadmap item 191c)
// with a stand-in for VS Code and for daponte: run by tests/test_pull.py. It checks which SolidWorks files are offered
// (those `daponte build --format solidworks` wrote under the package, an assembly first, then the newest), that the
// one picked is pulled into the open file (`daponte pull DOC --source FILE`), and what is said after.
// argv: a scratch folder.
"use strict";
const assert = require("assert");
const Module = require("module");
const fs = require("fs");
const path = require("path");
const [tmp] = process.argv.slice(2);

const pkg = path.join(tmp, "arm");
const file = path.join(pkg, "src", "arm.dp");
const mk = (p, t) => { fs.mkdirSync(path.dirname(p), { recursive: true }); fs.writeFileSync(p, t || ""); };
mk(path.join(pkg, "daponte.toml"), "[package]\nname = \"arm\"\n");
mk(file, "module arm { export const width = 30 mm; }\n");
const older = path.join(pkg, "build", "a_link_solidworks", "a_link.SLDPRT");
const newer = path.join(pkg, "build", "parts_cap_solidworks", "parts_cap.SLDPRT");
const asm = path.join(pkg, "build", "z_asm_solidworks", "z_asm.SLDASM");
mk(older); mk(newer); mk(asm);
mk(path.join(pkg, "build", "z_asm_solidworks", "~$z_asm.SLDASM"));  // SolidWorks' lock file: not offered
mk(path.join(pkg, "build", "parts_link.step"));                          // not a SolidWorks file
mk(path.join(pkg, "elsewhere", "loose.SLDPRT"));                          // not in a NAME_solidworks folder
fs.utimesSync(older, new Date(2020, 1, 1), new Date(2020, 1, 1));
fs.utimesSync(asm, new Date(2019, 1, 1), new Date(2019, 1, 1));  // the oldest, yet offered first: it is the assembly

const said = [];
const commands = {};
let picked = null;
const fake = {
  window: {
    activeTextEditor: null,
    showInformationMessage: m => said.push("info: " + m),
    showErrorMessage: m => said.push("error: " + m),
    showQuickPick: async (items) => { picked = items; return items[1]; },
    withProgress: async (o, f) => f(),
  },
  ProgressLocation: { Notification: 15 },
  workspace: { isTrusted: true, onDidSaveTextDocument: () => ({}) },
  commands: { registerCommand: (name, f) => { commands[name] = f; return {}; } },
};
const load = Module._load;
Module._load = function (req, ...rest) { return req === "vscode" ? fake : load.call(this, req, ...rest); };
const ev = require(path.join(__dirname, "..", "editors", "vscode", "editview.js"));

// daponte stood in for by node: it writes the arguments it was given, as daponte pull would say what it did
const argsFile = path.join(tmp, "args.json");
const stub = path.join(tmp, "stub.js");
fs.writeFileSync(stub, `require("fs").writeFileSync(${JSON.stringify(argsFile)}, JSON.stringify(process.argv.slice(2)));
console.log("pulled 1 value(s) from X into Y"); console.log("  width: 30 -> 34");`);
const launcher = () => ({ command: process.execPath, args: [stub], env: process.env });
const lines = [];
const context = { subscriptions: { push: () => {} }, extensionPath: "" };
ev.register(context, launcher, { appendLine: m => lines.push(m) });

(async () => {
  assert.deepStrictEqual(ev.solidWorksFiles(pkg), [asm, newer, older], "an assembly first, then the newest part");

  // no .dp file open: said, nothing run
  await commands["daponte.pullSolidWorks"]();
  assert.ok(said.pop().startsWith("info: Open the saved .dp file"));
  assert.ok(!fs.existsSync(argsFile));

  let saved = 0;
  fake.window.activeTextEditor = { document: { languageId: "daponte", isUntitled: false, uri: { fsPath: file, toString: () => file },
                                               save: async () => { saved += 1; } } };
  await commands["daponte.pullSolidWorks"]();
  assert.strictEqual(saved, 1, "the file is saved before it is pulled into");
  assert.deepStrictEqual(picked, [asm, newer, older]);
  assert.deepStrictEqual(JSON.parse(fs.readFileSync(argsFile, "utf8")), ["pull", newer, "--source", file]);
  assert.strictEqual(said.pop(), "info: pulled 1 value(s) from X into Y");
  assert.ok(lines.pop().includes("width: 30 -> 34"));

  // a package with no SolidWorks files yet
  fs.rmSync(path.join(pkg, "build"), { recursive: true });
  fs.rmSync(argsFile);
  await commands["daponte.pullSolidWorks"]();
  assert.ok(said.pop().startsWith("info: No SolidWorks file has been built"));
  assert.ok(!fs.existsSync(argsFile));
  console.log("ok");
})().catch(e => { console.error(e); process.exit(1); });
