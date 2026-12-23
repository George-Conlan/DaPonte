"""Write compiler/src/codes.dp (the diagnostic code registry and worked errors, item 177) from the Python tables.

python tools/gen_codes.py   (rewrites compiler/src/codes.dp)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from daponte.diagnostic_codes import CODES, PLANNED  # noqa: E402
from daponte.worked_errors import COMMANDS, EXAMPLES, RESOLVED  # noqa: E402


def q(t: str) -> str:
    return '"' + t.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t") + '"'


def files(x) -> str:
    if isinstance(x, dict):
        return "[" + ", ".join(f"File(path: {q(p)}, text: {q(t)})" for p, t in x.items()) + "]"
    return f"[File(path: \"\", text: {q(x)})]"


out = ["/// Every diagnostic code Da Ponte can report, with its plain-English meaning (spec 17.1), and for most a worked",
       "/// error (roadmap item 177): a short program that raises it and the same program fixed, shown by",
       "/// `daponte explain CODE`. Codes are stable: once released, a code keeps its meaning.",
       "module codes {",
       "    /// A file of a worked example: `path` is \"\" for a module body (shown as written), or the file's path in a",
       "    /// project (daponte.toml, src/main.dp, ...).",
       "    export record File { path: Text; text: Text; }",
       "",
       "    /// A worked error: what the fix does, the broken and fixed programs, whether it is met after `daponte resolve`,",
       "    /// and the commands that find it and fix it (\"\" when `daponte check` finds it).",
       "    export record Worked { fix: Text; broken: Array<File>; fixed: Array<File>; resolved: Bool; finds: Text; fixes: Text; }",
       "",
       "    /// What each code means.",
       "    export const meanings: Map<Text, Text> = ["]
out += [f"        {q(c)}: {q(m)}," for c, m in CODES.items()]
out[-1] = out[-1].rstrip(",")
out += ["    ];", "", "    /// Codes the spec defines for features not built yet: what each will mean, and the phase that adds it.",
        "    export const planned: Map<Text, Array<Text>> = ["]
out += [f"        {q(c)}: [{q(m)}, {q(w)}]," for c, (m, w) in PLANNED.items()]
out[-1] = out[-1].rstrip(",")
out += ["    ];", "", "    /// The worked errors.", "    export const worked: Map<Text, Worked> = ["]
for code, (fix, broken, fixed) in EXAMPLES.items():
    finds, fixes = "", ""
    if code in COMMANDS:
        finds, fixes = COMMANDS[code] if isinstance(COMMANDS[code], tuple) else (COMMANDS[code], None)
        fixes = fixes or ""
    out.append(f"        {q(code)}: Worked(fix: {q(fix)},\n            broken: {files(broken)},\n            fixed: {files(fixed)},\n"
               f"            resolved: {'true' if code in RESOLVED else 'false'}, finds: {q(finds)}, fixes: {q(fixes)}),")
out[-1] = out[-1].rstrip(",")
out += ["    ];", "", '''    fn block(fs: Array<File>) -> Array<Text> {
        var out: Array<Text> = [];
        for f in fs {
            if f.path == "" {
                out = out + ["    " + l for l in split(f.text, "\\n")];
            } else {
                out = out + ["    -- " + f.path] + ["    " + l for l in split(trimmed_lines(f.text), "\\n")];
            }
        }
        return out;
    }

    /// A text without the blank lines at its start and end (Python's strip("\\n")).
    fn trimmed_lines(t: Text) -> Text {
        var first = 0;
        var last = len(t);
        for i in 0..len(t) { if first == i && t[i] == "\\n" { first = i + 1; } }
        for k in 0..len(t) { if last == len(t) - k && last > first && t[len(t) - k - 1] == "\\n" { last = len(t) - k - 1; } }
        return slice(t, first, last);
    }

    /// What `daponte explain CODE` writes, or none when CODE is not a Da Ponte diagnostic code.
    export fn explained(code: Text) -> Option<Array<Text>> {
        const shown = match get(worked, code) {
            some(w) => ["", "Broken:"] + block(w.broken) + ["", "Fixed (" + w.fix + (if w.resolved { ", after `daponte resolve`" } else { "" }) + "):"]
                       + block(w.fixed)
                       + (if w.finds == "" { [] } else { ["", "Found by: daponte " + w.finds]
                          + (if w.fixes == "" { [] } else { ["Fixed by: daponte " + join(split(w.fixes, " && "), ", then daponte ")] }) }),
            none => []
        };
        return match get(meanings, code) {
            some(m) => some([code + ": " + m] + shown),
            none => match get(planned, code) {
                some(p) => some([code + ": " + p[0], "(planned: " + p[1] + "; not emitted by this build yet)"]),
                none => none
            }
        };
    }
}
''']
(Path(__file__).resolve().parents[1] / "compiler" / "src" / "codes.dp").write_text("\n".join(out), encoding="utf-8", newline="\n")
print(len(CODES), len(EXAMPLES))
