"""`daponte lsp` (spec 17.3): diagnostics, hover, definition and completion over LSP."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401

from daponte import std_cad
from daponte.lsp import Server, path_to_uri

ROOT = Path(__file__).resolve().parents[1]

PARTS = """module parts {
    /// Forearm length, from calipers.
    export const forearm = measured(180 mm ± 0.15 mm, source: "calipers");
    export enum Mode { hold, track }
    export record Link { length: Length; mass: Mass; }
    export const link = Link(length: forearm, mass: 84 g);
}
"""

MAIN = """module main {
    import self.parts as parts;
    @mechanics module m {
        import std.mechanics as mech;
        const x = parts.forearm * 2;
    }
    const y = parts.link.length;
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

class Lsp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "parts.dp").write_text(PARTS, encoding="utf-8")
        self.main = self.dir / "main.dp"
        self.main.write_text(MAIN, encoding="utf-8")
        self.uri = path_to_uri(str(self.main))
        self.s = Server()
        init = self.s.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertTrue(init[0]["result"]["capabilities"]["hoverProvider"])
        self.open(MAIN)

    def open(self, text: str) -> list:
        return self.s.handle({"jsonrpc": "2.0", "method": "textDocument/didOpen",
                              "params": {"textDocument": {"uri": self.uri, "text": text}}})

    def ask(self, method: str, line: int, char: int):
        out = self.s.handle({"jsonrpc": "2.0", "id": 7, "method": method,
                             "params": {"textDocument": {"uri": self.uri},
                                        "position": {"line": line, "character": char}}})
        return out[0]["result"]

    def test_diagnostics(self):
        msgs = self.open(MAIN.replace("parts.forearm * 2", "parts.forearm + 2 s"))
        diags = msgs[0]["params"]["diagnostics"]
        self.assertEqual(diags[0]["code"], "TYPE_UNIT_MISMATCH")
        self.assertEqual(diags[0]["range"]["start"]["line"], 4)
        self.assertEqual(self.open(MAIN)[0]["params"]["diagnostics"], [])

    def test_positions_are_in_utf16_units(self):
        # item 179h-8: an editor counts a column in UTF-16 units, so each emoji before a place is two
        line = '    const s = "\U0001F44D\U0001F44D"; const z = 2 mm; const w = z + 2 s;'
        msgs = self.open("module main {\n" + line + "\n}\n")
        diag = msgs[0]["params"]["diagnostics"][0]
        self.assertEqual(diag["range"]["start"], {"line": 1, "character": line.index("2 s;") + 2})
        self.open("module main {\n" + line.replace("z + 2 s", "z * 2") + "\n}\n")
        at = line.rindex("z") + 2
        h = self.ask("textDocument/hover", 1, at)
        self.assertEqual(h["range"]["start"], {"line": 1, "character": at})
        self.assertIn("Length", h["contents"]["value"])

    def test_hover_on_a_constant_from_another_file(self):
        h = self.ask("textDocument/hover", 4, 26)  # on `forearm` in parts.forearm
        text = h["contents"]["value"]
        self.assertIn("Forearm length, from calipers.", text)
        self.assertIn("Toleranced<Length>", text)
        self.assertIn("Data: measured: calipers", text)
        self.assertIn("parts.dp:3", text)

    def test_hover_on_an_annotation(self):
        h = self.ask("textDocument/hover", 2, 6)
        self.assertIn("**@mechanics**", h["contents"]["value"])
        self.assertIn("supported in this build", h["contents"]["value"])

    def test_definition_across_files(self):
        d = self.ask("textDocument/definition", 4, 26)
        self.assertEqual(Path(d["uri"].replace("file:///", "").replace("file://", "")).name, "parts.dp")
        self.assertEqual(d["range"]["start"]["line"], 2)

    def test_completion(self):
        names = {i["label"] for i in self.ask("textDocument/completion", 4, 24)}  # after `parts.`
        self.assertTrue({"forearm", "Mode", "Link", "link"} <= names)
        text = MAIN.replace("const x = parts.forearm * 2;", "const x = mech.")
        self.s.docs[self.uri].text = text  # unparsable while typing: the last good analysis is used
        names = {i["label"] for i in self.ask("textDocument/completion", 4, 23)}
        self.assertIn("ik", names)
        self.assertIn("chain", names)
        general = {i["label"] for i in self.ask("textDocument/completion", 6, 14)}
        self.assertTrue({"parts", "m", "match", "sqrt"} <= general)

    def test_references_are_the_dependents(self):
        refs = self.s.handle({"jsonrpc": "2.0", "id": 8, "method": "textDocument/references",
                              "params": {"textDocument": {"uri": self.uri}, "position": {"line": 4, "character": 26},
                                         "context": {"includeDeclaration": False}}})[0]["result"]
        lines = sorted((Path(r["uri"]).name, r["range"]["start"]["line"]) for r in refs)
        self.assertEqual(lines, [("main.dp", 4), ("main.dp", 6), ("parts.dp", 5)])

    @unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
    def test_code_lens_counts_affected_artifacts(self):
        text = (LENS)
        uri = path_to_uri(str(self.dir / "lens.dp"))
        self.s.handle({"jsonrpc": "2.0", "method": "textDocument/didOpen",
                       "params": {"textDocument": {"uri": uri, "text": text}}})
        lenses = self.s.handle({"jsonrpc": "2.0", "id": 9, "method": "textDocument/codeLens",
                                "params": {"textDocument": {"uri": uri}}})[0]["result"]
        titles = {l["command"]["arguments"][1]: l["command"]["title"] for l in lenses}
        self.assertEqual(titles, {"width": "affects 2 parts · 2 dependents", "c.bar": "affects 1 part · 1 dependent"})
        lenses = self.s.handle({"jsonrpc": "2.0", "id": 9, "method": "textDocument/codeLens",
                                "params": {"textDocument": {"uri": self.uri}}})[0]["result"]
        self.assertEqual(lenses, [])  # nothing in main.dp has dependents

    def test_impact_request(self):
        r = self.s.handle({"jsonrpc": "2.0", "id": 10, "method": "daponte/impact",
                           "params": {"textDocument": {"uri": self.uri}, "name": "parts.forearm",
                                      "to": "200 mm ± 0.1 mm"}})[0]["result"]
        self.assertEqual(r["schema"], "daponte.impact/1")
        self.assertEqual(r["target"]["after"], "200 mm ± 0.1 mm")
        by = {e["name"]: e for e in r["affected"]}
        self.assertEqual(by["m.x"]["status"], "changed")
        self.assertEqual(by["m.x"]["after"], "400 mm ± 0.2 mm")
        err = self.s.handle({"jsonrpc": "2.0", "id": 11, "method": "daponte/impact",
                             "params": {"textDocument": {"uri": self.uri}, "position": {"line": 0, "character": 0}}})
        self.assertIn("error", err[0])

    def test_stdio_framing(self):
        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "method": "textDocument/didOpen",
                 "params": {"textDocument": {"uri": self.uri, "text": "module m { const a: Length = 1 s; }"}}},
                {"jsonrpc": "2.0", "id": 2, "method": "shutdown"}, {"jsonrpc": "2.0", "method": "exit"}]
        data = b"".join(f"Content-Length: {len(b)}\r\n\r\n".encode() + b
                        for b in (json.dumps(m).encode() for m in msgs))
        r = subprocess.run([sys.executable, "-m", "daponte", "lsp"], input=data, capture_output=True,
                           env={"PYTHONPATH": str(ROOT / "src"), "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", ""),
                                **{k: v for k, v in __import__("os").environ.items() if k in ("HOME", "USERPROFILE", "DAPONTE_HOME", "PATH")}},
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr.decode())
        self.assertIn(b"TYPE_UNIT_MISMATCH", r.stdout)
        self.assertIn(b'"id": 2', r.stdout)


if __name__ == "__main__":
    unittest.main()
