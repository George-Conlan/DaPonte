// Roadmap item 191j: a CAD file into Da Ponte from the editor, for people who draw in CAD and don't write code.
// Right-click a .step/.stp file in the Explorer (or run "Da Ponte: Convert CAD File to Da Ponte Code") and pick whether
// to write milling jobs too; the part (or the whole assembly, one file per part) is converted and opened.
const vscode = require("vscode");
const cp = require("child_process");
const path = require("path");
const fs = require("fs");

function register(context, launcher, output) {
  context.subscriptions.push(vscode.commands.registerCommand("daponte.importCad", async (uri) => {
    if (!vscode.workspace.isTrusted) {
      vscode.window.showInformationMessage("Da Ponte runs its compiler to convert CAD files: trust this folder first (Restricted Mode).");
      return;
    }
    if (!uri) {
      const picked = await vscode.window.showOpenDialog({
        canSelectMany: false, openLabel: "Convert to Da Ponte",
        filters: { "STEP files (from SolidWorks, Onshape, Fusion, NX, CATIA, Creo, FreeCAD...)": ["step", "stp"] }
      });
      if (!picked || !picked.length) return;
      uri = picked[0];
    }
    const step = uri.fsPath;
    const choice = await vscode.window.showQuickPick([
      { label: "Convert", description: "the part, or every part of an assembly and one file placing them", cnc: false },
      { label: "Convert and write milling jobs", description: "also a 3-axis CNC job beside each part, to build for G-code", cnc: true }
    ], { placeHolder: `Convert ${path.basename(step)} to Da Ponte code` });
    if (!choice) return;
    const v = launcher();
    const args = [...v.args, "import", step, ...(choice.cnc ? ["--cnc"] : [])];
    output.clear();
    output.show(true);
    output.appendLine(`> daponte import ${path.basename(step)}${choice.cnc ? " --cnc" : ""}\n`);
    const code = await vscode.window.withProgress({
      location: vscode.ProgressLocation.Notification, title: `Converting ${path.basename(step)} to Da Ponte`, cancellable: true
    }, (progress, token) => new Promise(resolve => {
      const proc = cp.spawn(v.command, args, { env: v.env, cwd: path.dirname(step) });
      token.onCancellationRequested(() => proc.kill());
      const show = d => {
        const text = d.toString();
        output.append(text);
        const last = text.trim().split(/\r?\n/).pop();
        if (last) progress.report({ message: last.slice(0, 80) });
      };
      proc.stdout.on("data", show);
      proc.stderr.on("data", show);
      proc.on("error", err => { output.appendLine(err.message); resolve(-1); });
      proc.on("exit", c => resolve(c));
    }));
    const vey = step.replace(/\.(step|stp)$/i, ".dp");
    if (code === 0 && fs.existsSync(vey)) {
      await vscode.window.showTextDocument(vscode.Uri.file(vey));
      vscode.window.showInformationMessage(`Da Ponte: ${path.basename(step)} converted. See the Da Ponte output for each part.`);
    } else if (!v.python && code !== 0) {
      vscode.window.showErrorMessage("Da Ponte: converting CAD files needs Da Ponte run from its source with CadQuery for now; the downloadable Da Ponte does not convert them yet. See the Da Ponte output.");
    } else if (code !== 0) {
      vscode.window.showErrorMessage(`Da Ponte: ${path.basename(step)} was not converted; the Da Ponte output says why.`);
    }
  }));
}

module.exports = { register };
