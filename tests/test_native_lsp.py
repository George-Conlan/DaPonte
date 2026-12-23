"""`daponte lsp` by the compiler written in Da Ponte (roadmap item 178m): the server `daponte lsp` runs must answer an
editor as the Python server (lsp.py, `daponte lsp --python`) answers it, to the byte: diagnostics on open and change
(checking, then evaluating; a file imported with an error; a syntax error), hover on constants, functions, enums,
imports and annotations, go to definition across files, completion (members of a module, a standard module after
the text stopped parsing, the names in scope), references, code lenses and daponte/impact (with a new value for a
constant in another file, and the errors it gives)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401

from daponte import native, std_cad
from daponte.lsp import path_to_uri

ROOT = Path(__file__).resolve().parents[1]

PARTS = """module parts {
    /// Forearm length, from calipers.
    export const forearm = measured(180 mm ± 0.15 mm, source: "calipers");
    export enum Mode { hold, track }
    export record Link { length: Length; mass: Mass; }
    export const link = Link(length: forearm, mass: 84 g);
    export fn twice(x: Length) -> Length = x * 2;
}
"""

MAIN = """module main {
    import self.parts as parts;
    @mechanics module m {
        import std.mechanics as mech;
        const x = parts.forearm * 2;
    }
    const y = parts.link.length;
    const mode = parts.Mode.hold;
    fn grow(a: Length) -> Length {
        const b = a + parts.twice(a);
        return b * 2;
    }
    const z = grow(y);
}
"""

LENS = """module lens {
    const width = 20 mm;
    @cad module c {
        import std.cad as cad;
        export const bar = cad.box([180 mm, width, 8 mm]);
        export const drilled = cad.translate(bar, x: 1 mm);
    }
}
"""

BAD = "module bad {\n    export const a: Length = 1 s;\n}\n"
USES_BAD = "module ub {\n    import self.bad as bad;\n    /// floating doc\n\n    const b = bad.a;\n}\n"
EVALS = "module ev {\n    const xs = [1, 2, 3];\n    const k = xs[5];\n}\n"


def frames(b: bytes) -> list:
    out = []
    while b:
        head, _, rest = b.partition(b"\r\n\r\n")
        length = int(head.split(b":")[1])
        out.append(json.loads(rest[:length].decode("utf-8")))
        b = rest[length:]
    return out


@unittest.skipUnless(shutil.which("g++"), "needs g++")
class NativeLsp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            native.compiler()
        except (native.NativeUnavailable, native.NotCompiled) as err:
            raise unittest.SkipTest(f"the compiler written in Da Ponte is not built here: {err}")

    def test_an_editor_is_answered_as_python_answers_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            files = {"parts.dp": PARTS, "main.dp": MAIN, "bad.dp": BAD, "ub.dp": USES_BAD, "ev.dp": EVALS}
            if std_cad.available():
                files["lens.dp"] = LENS
            for name, text in files.items():
                (d / name).write_text(text, encoding="utf-8")
            uri, ub, ev = (path_to_uri(str(d / n)) for n in ("main.dp", "ub.dp", "ev.dp"))
            n = [100]

            def req(method, params):
                n[0] += 1
                return {"jsonrpc": "2.0", "id": n[0], "method": method, "params": params}

            def note(method, params):
                return {"jsonrpc": "2.0", "method": method, "params": params}

            def at(u, line, ch, **more):
                return dict({"textDocument": {"uri": u}, "position": {"line": line, "character": ch}}, **more)

            def changed(u, text):
                return note("textDocument/didChange", {"textDocument": {"uri": u}, "contentChanges": [{"text": text}]})

            msgs = [req("initialize", {}), note("textDocument/didOpen", {"textDocument": {"uri": uri, "text": MAIN}})]
            for line, ch in ((4, 26), (4, 20), (2, 6), (3, 9), (6, 24), (7, 26), (9, 16), (9, 31), (12, 14), (0, 0)):
                msgs.append(req("textDocument/hover", at(uri, line, ch)))
            for line, ch in ((4, 26), (6, 24), (7, 26), (12, 14), (9, 31), (0, 0)):
                msgs.append(req("textDocument/definition", at(uri, line, ch)))
            for line, ch in ((4, 24), (6, 14), (7, 26), (2, 0)):
                msgs.append(req("textDocument/completion", at(uri, line, ch)))
            msgs.append(changed(uri, MAIN.replace("const x = parts.forearm * 2;", "const x = mech.")))
            msgs.append(req("textDocument/completion", at(uri, 4, 23)))
            msgs.append(req("textDocument/hover", at(uri, 6, 24)))
            msgs.append(changed(uri, MAIN))
            for incl in (False, True):
                msgs.append(req("textDocument/references", at(uri, 4, 26, context={"includeDeclaration": incl})))
            msgs.append(req("textDocument/references", at(uri, 8, 8, context={"includeDeclaration": False})))
            if std_cad.available():
                lens = path_to_uri(str(d / "lens.dp"))
                msgs.append(note("textDocument/didOpen", {"textDocument": {"uri": lens, "text": LENS}}))
                msgs.append(req("textDocument/codeLens", {"textDocument": {"uri": lens}}))
            msgs.append(req("textDocument/codeLens", {"textDocument": {"uri": uri}}))
            msgs.append(req("daponte/impact", {"textDocument": {"uri": uri}, "name": "parts.forearm", "to": "200 mm ± 0.1 mm"}))
            msgs.append(req("daponte/impact", {"textDocument": {"uri": uri}, "name": "y"}))
            msgs.append(req("daponte/impact", {"textDocument": {"uri": uri}, "name": "nothing"}))
            msgs.append(req("daponte/impact", {"textDocument": {"uri": uri}, "name": "parts.forearm", "to": "2 s +"}))
            msgs.append(req("daponte/impact", at(uri, 0, 0)))
            msgs.append(changed(uri, MAIN.replace("parts.forearm * 2", "parts.forearm + 2 s")))
            msgs.append(req("daponte/impact", {"textDocument": {"uri": uri}, "name": "y"}))
            # positions in UTF-16 units: each emoji before a place is two (item 179h-8)
            wide = 'module main {\n    const s = "\U0001F44D\U0001F44D"; const z = 2 mm; const w = z + 2 s;\n}\n'
            msgs.append(changed(uri, wide))
            msgs.append(changed(uri, wide.replace("z + 2 s", "z * 2")))
            for ch in (52, 53, 54, 60, 64):
                msgs.append(req("textDocument/hover", at(uri, 1, ch)))
                msgs.append(req("textDocument/definition", at(uri, 1, ch)))
            msgs.append(changed(uri, "module m { const a = ; }"))
            msgs.append(note("textDocument/didOpen", {"textDocument": {"uri": ub, "text": USES_BAD}}))
            msgs.append(note("textDocument/didOpen", {"textDocument": {"uri": ev, "text": EVALS}}))
            msgs.append(note("textDocument/didClose", {"textDocument": {"uri": ev}}))
            msgs.append(req("textDocument/hover", at(ev, 1, 12)))
            msgs.append(req("unknown/method", {}))
            msgs += [req("shutdown", None), note("exit", None)]
            data = b"".join(f"Content-Length: {len(b)}\r\n\r\n".encode() + b
                            for b in (json.dumps(m, ensure_ascii=False).encode("utf-8") for m in msgs))
            env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONIOENCODING="utf-8")
            env.pop("DAPONTE_EVAL", None)
            ran = [subprocess.run([sys.executable, "-m", "daponte", "lsp"] + extra, input=data, capture_output=True, env=env,
                                  timeout=900) for extra in ([], ["--python"])]
        vey, py = ran
        self.assertEqual((vey.returncode, py.returncode), (0, 0), vey.stderr.decode("utf-8", "replace")[-2000:])
        got, want = frames(vey.stdout), frames(py.stdout)
        self.assertEqual(len(got), len(want))
        for a, b in zip(got, want):
            self.assertEqual(a, b)
        self.assertEqual(vey.stdout, py.stdout)
        self.assertIn(b"TYPE_UNIT_MISMATCH", vey.stdout)


if __name__ == "__main__":
    unittest.main()
