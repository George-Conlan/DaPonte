"""SolidWorks in the editing loop (roadmap 191c): `daponte build --format solidworks` writes the file's dimensions into
the SolidWorks document as global variables, and `daponte pull` writes the values changed there back into the source.

Checked here: which constants are dimensions and what they are called in SolidWorks; how numbers are written and
read (units, a document's own length unit, expressions refused); that pulling rewrites only the numbers changed and
leaves units, tolerances and comments as written; that the compiler written in Da Ponte does all of it as pull.py
does, on a made-up source and every example; and, where SolidWorks is installed, the whole loop: build, change two
dimensions in SolidWorks, pull them back with each compiler, and build again from the new numbers.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from daponte import pull

ROOT = Path(__file__).resolve().parents[1]

SRC = """module a {
    // the size
    export const width = 30 mm;            // stays a comment
    const long_one = 1_2.5e1 mm;
    const fit = 12 mm + 0.018 mm - 0 mm tol;
    const span = 180 mm ± 0.15 mm;
    const tilt = 0.5 rad;
    const pause = 3 s;
    const hot = 20 degC;
    const count = 4;
    const doubled = 2 * 30 mm;
    module b { export const width = 3 deg; const inch = 2 inch; }
    fn f() -> Length { const local = 5 mm; return local; }
}
"""


class Dimensions(unittest.TestCase):
    def test_what_counts_and_its_name(self):
        ds = pull.dimensions(SRC)
        self.assertEqual([pull.sw_equation(d) for d in ds],
                         ['"a.width" = 30mm', '"long_one" = 125mm', '"fit" = 12mm', '"span" = 180mm',
                          '"tilt" = 28.64789deg', '"a.b.width" = 3deg', '"inch" = 50.8mm'])

    def test_the_number_is_found_where_it_is_written(self):
        for d in pull.dimensions(SRC):
            written = SRC[d.start:d.end]
            self.assertEqual(float(written.replace("_", "")), d.value, written)

    def test_numbers_written(self):
        cases = {30: "30", 12.5: "12.5", -0.000001: "-0.000001", 0.1 + 0.2: "0.3", 1e6 / 3: "333333.333333",
                 -0.0000004: "0", 2.0000005: "2.000001", 0: "0"}
        for x, want in cases.items():
            self.assertEqual(pull.number_text(x), want, x)

    def test_values_read_from_solidworks(self):
        mm = 0  # swMM
        cases = [('"w" = 42.5mm', False, mm, 42.5), ('"w"= 0.5in', False, mm, 12.7), ('"w" = 2"', False, mm, 50.8),
                 ('"w" = 1ft', False, mm, 304.8), ('"w" = 0.2m', False, mm, 200.0), ('"w" = 3cm', False, mm, 30.0),
                 ('"w" = 2', False, 3, 50.8), ('"w" = 2', False, mm, 2.0), ('"w" = +5mm', False, mm, 5.0),
                 ('"a" = 30deg', True, mm, 30.0), ('"a" = 1rad', True, mm, 57.29577951308232), ('"a" = 15', True, 3, 15.0)]
        for eq, angle, unit, want in cases:
            self.assertAlmostEqual(pull.sw_value(eq, angle, unit), want, places=9, msg=eq)
        for eq, angle in [('"w" = "d"*2', False), ('"w" = 30deg', False), ('"a" = 3mm', True), ('"w" = 1_0mm', False),
                          ("no equals", False), ('"w" = ', False)]:
            self.assertIsNone(pull.sw_value(eq, angle, mm), eq)

    def test_pulled_changes_only_the_numbers(self):
        ds = pull.dimensions(SRC)
        r = pull.pulled(SRC, ds, ['"A.WIDTH" = 34mm', '"fit_" = 0.5in', '"tilt"= 30deg', '"span" = 180mm',
                                  '"a.b.width" = "x" + 1', '"long_one" = 125.0000001mm'], 0)
        self.assertEqual(r.changed, ["a.width: 30 -> 34", "fit: 12 -> 12.7", "tilt: 0.5 -> 0.523599"])
        self.assertEqual(r.skipped, ['a.b.width: "a.b.width" = "x" + 1 is not a number with a unit of angle, so it was left as it is'])
        want = (SRC.replace("width = 30 mm;", "width = 34 mm;").replace("fit = 12 mm +", "fit = 12.7 mm +")
                .replace("tilt = 0.5 rad", "tilt = 0.523599 rad"))
        self.assertEqual(r.text, want)

    def test_an_exact_name_wins_over_the_renamed_one(self):
        ds = pull.dimensions("module m { const thickness = 8 mm; }")
        r = pull.pulled("module m { const thickness = 8 mm; }", ds, ['"thickness_" = 9mm', '"thickness" = 10mm'], 0)
        self.assertEqual(r.changed, ["thickness: 8 -> 10"])
        r = pull.pulled("module m { const thickness = 8 mm; }", ds, ['"thickness_" = 9mm'], 0)
        self.assertEqual(r.changed, ["thickness: 8 -> 9"])


class EditorCommand(unittest.TestCase):
    """Da Ponte: Pull Dimensions from SolidWorks, in VS Code, with stand-ins for VS Code and daponte."""

    def test_offers_the_files_built_and_pulls_the_one_picked(self):
        if shutil.which("node") is None:
            self.skipTest("needs node")
        with tempfile.TemporaryDirectory() as tmp:
            p = subprocess.run(["node", str(ROOT / "tests" / "pull_command_check.js"), tmp], capture_output=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))


def _native():
    from daponte import native

    try:
        return native.compiler()
    except (native.NativeUnavailable, native.NotCompiled) as err:
        raise unittest.SkipTest(f"the native compiler is not available: {err}")


def _python_pull_dims(text: str, equations: list, unit: int) -> str:
    """What `daponte --pull-dims` prints, worked out with pull.py."""
    ds = pull.dimensions(text)
    r = pull.pulled(text, ds, equations, unit)
    return "".join(f"@@dim {pull.sw_equation(d)}\n" for d in ds) + "".join(f"@@changed {c}\n" for c in r.changed) \
        + "".join(f"@@skipped {s}\n" for s in r.skipped) + "@@text\n" + r.text + "\n"


class BothCompilers(unittest.TestCase):
    """The compiler written in Da Ponte finds the same dimensions, names them the same, and pulls the same."""

    @classmethod
    def setUpClass(cls):
        cls.exe = _native()

    def native_pull_dims(self, text: str, equations: list, unit: int) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            src, eqs = Path(tmp) / "s.dp", Path(tmp) / "e.txt"
            src.write_text(text, encoding="utf-8", newline="\n")
            eqs.write_text("\n".join(equations) + "\n", encoding="utf-8", newline="\n")
            p = subprocess.run([str(self.exe), "--pull-dims", str(src), str(eqs), str(unit)], capture_output=True)
            self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
            return p.stdout.decode("utf-8").replace("\r\n", "\n")

    def test_made_up_source(self):
        eqs = ['"A.WIDTH" = 34mm', '"fit_" = 0.5in', '"tilt"= 30deg', '"a.b.width" = "x" + 1', '"inch" = 3', '"span" = 7.25in']
        for unit in (0, 3):
            self.assertEqual(self.native_pull_dims(SRC, eqs, unit), _python_pull_dims(SRC, eqs, unit))

    def test_astronomical_lengths_are_no_dimensions(self):
        """1 AU is 1.5e14 mm: past a million kilometres a length is no part's dimension, and is not sent to SolidWorks
        (the compiler written in Da Ponte once stopped with INT_OVERFLOW writing it in millionths)."""
        text = "module m {\n    export const r = 1 AU;\n    export const far = 4.2 ly;\n    export const near = 9e8 m;\n" \
               "    export const plate = 30 mm;\n}\n"
        self.assertEqual([d.name for d in pull.dimensions(text)], ["near", "plate"])
        self.assertEqual(self.native_pull_dims(text, ['"plate" = 31mm'], 0), _python_pull_dims(text, ['"plate" = 31mm'], 0))

    def test_every_example(self):
        files = sorted(p for p in (ROOT / "examples").rglob("*.dp") if "build" not in p.parts)
        seen = 0
        for f in files:
            text = f.read_text(encoding="utf-8")
            ds = pull.dimensions(text, str(f))
            # every dimension moved: lengths by 1.5 mm, angles by 2 degrees, every other one in inches
            eqs = [f'"{d.name}" = ' + (f"{pull.number_text(d.value * d.to_sw + 2)}deg" if d.angle else
                                         f"{pull.number_text((d.value * d.to_sw + 1.5) / 25.4)}in" if k % 2 else
                                         f"{pull.number_text(d.value * d.to_sw + 1.5)}mm") for k, d in enumerate(ds)]
            seen += len(ds)
            with self.subTest(f.name):
                self.assertEqual(self.native_pull_dims(text, eqs, 0), _python_pull_dims(text, eqs, 0))
        self.assertGreaterEqual(seen, 31)  # the examples write 31 dimensions as plain numbers with units


def _edit_in_solidworks(doc: Path, changes: dict) -> None:
    """Global variables set in SolidWorks itself, as Tools > Equations sets them, and the document saved."""
    import pythoncom
    import win32com.client
    from win32com.client import VARIANT

    from daponte import solidworks

    def ref():
        return VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)

    sw, shared = solidworks.start(pythoncom, win32com, [doc])
    try:
        m = sw.OpenDoc6(str(doc), 1, 1, "", ref(), ref())
        solidworks._is(m, doc)  # not a document of the same name left open elsewhere
        eq = m.GetEquationMgr
        for i in range(eq.GetCount):
            name = eq.Equation(i).split('"')[1]
            if name in changes:
                eq._oleobj_.Invoke(eq._oleobj_.GetIDsOfNames("Equation"), 0, pythoncom.DISPATCH_PROPERTYPUT, False, i,
                                   f'"{name}" = {changes[name]}')
        m.ForceRebuild3(False)
        assert m.Save3(1, ref(), ref())
    finally:
        solidworks.close_ours(sw, shared, [doc])
        pythoncom.CoUninitialize()


class InSolidWorks(unittest.TestCase):
    """The whole loop, where SolidWorks is installed (Windows)."""

    @classmethod
    def setUpClass(cls):
        from daponte import solidworks

        if not solidworks.available():
            raise unittest.SkipTest("SolidWorks is not installed here")

    def daponte(self, *args, cwd):
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONIOENCODING="utf-8")
        p = subprocess.run([sys.executable, "-m", "daponte", *args], cwd=cwd, env=env, capture_output=True, timeout=1800)
        return p.returncode, p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace")

    def loop(self, python: bool):
        flag = ["--python"] if python else []
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "forearm"
            shutil.copytree(ROOT / "examples" / "forearm", pkg, ignore=shutil.ignore_patterns("build"))
            source = pkg / "src" / "forearm.dp"
            before = source.read_text(encoding="utf-8")
            code, out = self.daponte("build", "src/forearm.dp", "--format", "solidworks", "--out", "build", *flag, cwd=pkg)
            self.assertEqual(code, 0, out)
            self.assertIn("4 dimensions as global variables", out)
            self.assertIn('SolidWorks keeps "thickness" for itself, so it is "thickness_" there', out)
            doc = pkg / "build" / "parts_forearm_solidworks" / "parts_forearm.SLDPRT"
            _edit_in_solidworks(doc, {"width": "34mm", "thickness_": "0.375in"})
            code, out = self.daponte("pull", str(doc), *flag, cwd=pkg)
            self.assertEqual(code, 0, out)
            self.assertIn("pulled 2 value(s)", out)
            self.assertIn("width: 30 -> 34", out)
            self.assertIn("thickness: 8 -> 9.525", out)
            after = source.read_text(encoding="utf-8")
            self.assertEqual(after, before.replace("width     = 30 mm;", "width     = 34 mm;")
                             .replace("thickness = 8 mm;", "thickness = 9.525 mm;"))
            code, out = self.daponte("pull", str(doc), *flag, cwd=pkg)  # nothing new: the file stays as it is
            self.assertEqual(code, 0, out)
            self.assertIn("already has the values", out)
            self.assertEqual(source.read_text(encoding="utf-8"), after)
            code, out = self.daponte("build", "src/forearm.dp", "--out", "build", *flag, cwd=pkg)
            self.assertEqual(code, 0, out)
            self.assertIn("214 × 34 × 9.525 mm", out)  # built from the numbers pulled (180 between the bores, plus the width)

    def test_with_the_compiler_written_in_daponte(self):
        _native()
        self.loop(python=False)

    def test_with_python(self):
        self.loop(python=True)

    def test_a_document_daponte_did_not_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out = self.daponte("pull", str(Path(tmp) / "none.SLDPRT"), cwd=tmp)
            self.assertEqual(code, 1)
            self.assertIn("no such file", out)


if __name__ == "__main__":
    unittest.main()
