"""`daponte fmt` (roadmap item 29): canonical layout that is idempotent and never changes meaning."""

import contextlib
import dataclasses
import io
import re
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401

from daponte.cli import main
from daponte.fmt import format_source
from daponte.parser import parse_source
from daponte.source import SourceFile
from daponte.units import Unit

ROOT = Path(__file__).resolve().parents[1]
SPANS = {"span", "name_span", "attr_span", "var_span", "bind_span"}


def tree(text: str):
    """The parsed program without source positions: what the code means, not where it sits."""
    def dump(node):
        if isinstance(node, list):
            return [dump(x) for x in node]
        if isinstance(node, tuple):  # a map literal's entries, key and value
            return tuple(dump(x) for x in node)
        if isinstance(node, Unit):
            return node.text
        if dataclasses.is_dataclass(node) and not isinstance(node, type):
            return (type(node).__name__, tuple((f.name, dump(getattr(node, f.name)))
                                               for f in dataclasses.fields(node) if f.name not in SPANS),
                    getattr(node, "doc", None))
        return node
    return dump(parse_source(SourceFile("<x>", text)))


def comments(text: str) -> list[str]:
    return [m.strip() for m in re.findall(r"(?://|#)[^\n]*", text) if '"' not in m]


class Properties(unittest.TestCase):
    def test_every_example_is_stable_and_keeps_its_meaning_and_comments(self):
        files = sorted((ROOT / "examples").rglob("*.dp"))
        self.assertGreater(len(files), 10)
        for f in files:
            src = f.read_text(encoding="utf-8")
            once = format_source(src)
            self.assertEqual(format_source(once), once, f"not idempotent: {f}")
            self.assertEqual(tree(once), tree(src), f"meaning changed: {f}")
            self.assertEqual(comments(once), comments(src), f"comments changed: {f}")


class Style(unittest.TestCase):
    def fmt(self, src: str) -> str:
        return format_source(src)

    def test_spacing(self):
        src = ("module m{\nconst a=1+2*3;\nconst b:Length=-a*1 mm;\nconst c=f(a,b)[0];\n"
               "const g:Array<Length> =[1 mm,2 mm];\nconst v=9.81 [m/s^2];\nconst ok=!a&&b<c;\n"
               "fn f<T>(x:T)->T=x;\nconst t=x.y.z;\n}\n")
        want = ("module m {\n    const a = 1 + 2 * 3;\n    const b: Length = -a * 1 mm;\n    const c = f(a, b)[0];\n"
                "    const g: Array<Length> = [1 mm, 2 mm];\n    const v = 9.81 [m/s^2];\n    const ok = !a && b < c;\n"
                "    fn f<T>(x: T) -> T = x;\n    const t = x.y.z;\n}\n")
        self.assertEqual(self.fmt(src), want)

    def test_ranges(self):
        src = "module m {\nfn h(n: Int) -> Int {\nfor i in 0 .. n { }\nreturn 0;\n}\nconst q = choose in 150 mm..250 mm;\n}\n"
        want = ("module m {\n    fn h(n: Int) -> Int {\n        for i in 0..n { }\n        return 0;\n    }\n"
                "    const q = choose in 150 mm .. 250 mm;\n}\n")
        self.assertEqual(self.fmt(src), want)

    def test_unparsable_input_is_refused(self):
        from daponte.diagnostics import DaPonteError
        with self.assertRaises(DaPonteError):
            self.fmt("module m { const a = ; }")

    def test_indentation_blank_lines_and_comments(self):
        src = ("// header\n\n\n\nmodule m {\n\n\n  const a = 1;   // trailing\n\n\n\n  /// docs\n"
               "  fn f(x: Length) -> Length {\n      var s = x;\n      return s;\n  }\n\n}\n\n\n")
        want = ("// header\n\nmodule m {\n    const a = 1;  // trailing\n\n    /// docs\n"
                "    fn f(x: Length) -> Length {\n        var s = x;\n        return s;\n    }\n}\n")
        self.assertEqual(self.fmt(src), want)

    def test_continuations_and_brackets(self):
        src = ("module m {\nconst arm = mech.chain(base: base, joints: [\nmech.revolute(name: \"a\"),\n"
               "mech.revolute(name: \"b\")\n], tool: [0 mm, 0 mm, 1 mm]);\nfn f() -> Length =\n1 mm\n+ 2 mm;\n}\n")
        want = ("module m {\n    const arm = mech.chain(base: base, joints: [\n        mech.revolute(name: \"a\"),\n"
                "        mech.revolute(name: \"b\")\n    ], tool: [0 mm, 0 mm, 1 mm]);\n    fn f() -> Length =\n"
                "        1 mm\n        + 2 mm;\n}\n")
        self.assertEqual(self.fmt(src), want)

    def test_source_text_of_tokens_is_kept(self):
        out = self.fmt('module m {\nconst a = 1_000 +/- 5;\nconst s = "a  b";\nconst d = 90°;\n}\n')
        self.assertIn("1_000 +/- 5", out)
        self.assertIn('"a  b"', out)
        self.assertIn("90°", out)

    def test_line_endings_and_tabs(self):
        self.assertEqual(self.fmt("module m {\r\n\tconst a = 1;  \r\n}"), "module m {\n    const a = 1;\n}\n")


class Command(unittest.TestCase):
    def test_check_and_rewrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.dp"
            f.write_text("module m{const a=1;}", encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(["fmt", tmp, "--check"]), 1)
                self.assertEqual(f.read_text(encoding="utf-8"), "module m{const a=1;}")  # --check changes nothing
                self.assertEqual(main(["fmt", tmp]), 0)
                self.assertEqual(main(["fmt", tmp, "--check"]), 0)
            self.assertEqual(f.read_text(encoding="utf-8"), "module m { const a = 1; }\n")
            self.assertIn("would reformat", out.getvalue())


if __name__ == "__main__":
    unittest.main()
