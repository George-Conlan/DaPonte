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


    def test_examples_and_fixtures_check_and_evaluate_the_same_after_formatting(self):
        """Every example and test fixture that parses: formatted once it is stable, its diagnostics are the same, and
        a light one (no CAD, FEA or machining) evaluates to the same values."""
        from daponte.diagnostics import DaPonteError
        from daponte.driver import check_text, evaluate
        from daponte.evaluator import fmt_value

        heavy = re.compile(r"std\.(cad|fea|cfd|cnc|mill|lathe|print3d|lpbf|lattice|pcb|board|schematic|sim|drawing)")
        slow = {"riscv_chip.dp", "electric_aircraft.dp", "ground_robots.dp", "turbojet_ecu.dp"}  # seconds each
        files = sorted((ROOT / "examples").rglob("*.dp")) + sorted((ROOT / "tests" / "fixtures").rglob("*.dp"))
        evaluated = 0
        for f in files:
            src = f.read_text(encoding="utf-8")
            try:
                once = format_source(src, str(f))
            except DaPonteError:
                continue  # a fixture written not to parse
            with self.subTest(file=str(f.relative_to(ROOT))):
                self.assertEqual(format_source(once), once)
                before, after = check_text(src, str(f), f), check_text(once, str(f), f)
                self.assertEqual([(d.code, d.message) for d in after.diags], [(d.code, d.message) for d in before.diags])
                if before.ok and not heavy.search(src) and f.name not in slow and evaluated < 60:
                    evaluated += 1
                    shown = [[(s.qualified, re.sub(r"\b[0-9a-f]{12,}\b", "<rev>", fmt_value(v)))  # a source hash
                              for s, v in evaluate(r).values] for r in (before, after)]
                    self.assertEqual(shown[1], shown[0])
        self.assertGreater(evaluated, 30)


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

    def test_words_the_parser_reads_by_place_keep_their_space(self):
        src = ("module m {\nfn h(n: Int) -> Int {\nconst a = [x * 2 for x in [1, 2]];\nfor i in (n - 1)..(n + 2) { }\n"
               "for k in -3..3 { }\nfor j in xs[0]..n { }\nreturn 0;\n}\nconst c = choose in [1 mm, 2 mm];\n"
               "const q = choose in 1 mm..2 mm minimizing -q subject to [q > 1 mm];\n}\n")
        want = ("module m {\n    fn h(n: Int) -> Int {\n        const a = [x * 2 for x in [1, 2]];\n"
                "        for i in (n - 1)..(n + 2) { }\n        for k in -3..3 { }\n        for j in xs[0]..n { }\n"
                "        return 0;\n    }\n    const c = choose in [1 mm, 2 mm];\n"
                "    const q = choose in 1 mm .. 2 mm minimizing -q subject to [q > 1 mm];\n}\n")
        self.assertEqual(self.fmt(src), want)

    def test_simple_powers_stay_tight(self):
        src = "module m {\nconst a = 3 cm^2;\nconst b = (a + 1)^2 + r ^ 3 + 2 ^ -1 + f(x) ^ 2;\n}\n"
        want = "module m {\n    const a = 3 cm^2;\n    const b = (a + 1)^2 + r^3 + 2 ^ -1 + f(x)^2;\n}\n"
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
