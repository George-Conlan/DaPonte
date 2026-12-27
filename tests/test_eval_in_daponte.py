"""The evaluator written in Da Ponte (roadmap item 178k): compiler/src/eval.dp works out a checked program's constants and
prints them as `daponte eval` does, to the last digit.

Every source the test suite checks (tests/fixtures/checker_corpus.txt.gz) is evaluated by both: where the evaluator in
Da Ponte works one out, the two print the same (the values, their tolerance reports and the data they rest on); where it
stops on an error, it is the same error. What it does not work out yet (the standard modules written in Python) it
refuses by name, as NOT_EVALUATED, and that is counted, not compared. Sources the Python checker rejects are left to
the checker's own test (tests/test_selfhost_checker.py)."""

import contextlib
import importlib.util
import gzip
import io
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401
from needs_tools import missing, said

from daponte import native
from daponte.cli import main as cli_main
from daponte.driver import check_file

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "tests" / "fixtures" / "checker_corpus.txt.gz"
SHEETS = (".svg", ".dxf", ".pdf")  # drawings: their numbers from Open CASCADE, which can differ in the last digit
NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def same_sheet(case, a: bytes, b: bytes, name: str) -> None:
    """Two drawing files the same but for a number's last written digit (a kernel's rounding noise, 0.011 at most);
    a PDF's lengths and offsets, which follow from its numbers, are left out."""
    def parts(data):
        t = data.decode("utf-8")
        if name.endswith(".pdf"):
            t = re.sub(r"/Length \d+", "/Length", t.split("\nxref\n")[0])
        return NUMBER.split(t), NUMBER.findall(t)
    (ta, na), (tb, nb) = parts(a), parts(b)
    case.assertEqual(ta, tb, name)
    case.assertEqual(len(na), len(nb), name)
    far = [(x, y) for x, y in zip(na, nb) if abs(float(x) - float(y)) > 0.011]
    case.assertEqual(far, [], name)


def assembly_tree(path) -> list:
    """An assembly's STEP as a CAD tool reads it (Open CASCADE's XCAF reader): the assembly's name, then each
    instance's name, its part's name, its placement (rounded), its part's volume (mm^3) and its colour."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.Quantity import Quantity_Color
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDF import TDF_Label, TDF_LabelSequence
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.XCAFDoc import XCAFDoc_ColorTool, XCAFDoc_ColorType, XCAFDoc_DocumentTool

    def name(label):
        attr = TDataStd_Name()
        return attr.Get().ToExtString() if label.FindAttribute(TDataStd_Name.GetID_s(), attr) else ""

    doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    reader = STEPCAFControl_Reader()
    reader.SetColorMode(True)
    reader.SetNameMode(True)
    reader.ReadFile(str(path))
    reader.Transfer(doc)
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    colours = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
    tops, out = TDF_LabelSequence(), []
    shapes.GetFreeShapes(tops)
    for i in range(1, tops.Length() + 1):
        out.append(name(tops.Value(i)))
        parts = TDF_LabelSequence()
        shapes.GetComponents_s(tops.Value(i), parts)
        for j in range(1, parts.Length() + 1):
            ref = TDF_Label()
            shapes.GetReferredShape_s(parts.Value(j), ref)
            shape = shapes.GetShape_s(ref)
            props = GProp_GProps()
            BRepGProp.VolumeProperties_s(shape, props)
            t = shapes.GetLocation_s(parts.Value(j)).Transformation()
            colour = Quantity_Color()
            solid = TopExp_Explorer(shape, TopAbs_SOLID)
            got = XCAFDoc_ColorTool.GetColor_s(ref, XCAFDoc_ColorType.XCAFDoc_ColorSurf, colour) or \
                (solid.More() and colours.GetColor(solid.Current(), XCAFDoc_ColorType.XCAFDoc_ColorSurf, colour))
            out.append((name(parts.Value(j)), name(ref), [round(t.Value(a, b), 6) + 0.0 for a in (1, 2, 3) for b in (1, 2, 3, 4)],
                        round(props.Mass(), 2), tuple(round(c, 3) for c in (colour.Red(), colour.Green(), colour.Blue())) if got else None))
    return out


# sources whose answers follow a part's mesh (std.mill3d's point milling leans the tool as the triangles lie)
FOLLOWS_THE_MESH = {"mill3d.dp"}
STD_SOURCES = ROOT / "tests" / "fixtures" / "eval_std"  # one source per standard module the evaluator in Da Ponte works out
SEP = "\n␞␞␞ source ␞␞␞\n"
# tests/run_all.py runs this class as several jobs at once: DAPONTE_TEST_PART "k/n" is the k-th of n shares. The
# examples and standard sources are dealt out among the shares; the other tests go one to a share in turn.
PART = __import__("os").environ.get("DAPONTE_TEST_PART", "1/1")
K, N = (int(x) for x in PART.split("/"))
DEALT = ("test_every_example", "test_the_standard_modules_written_out_in_daponte")


def mine(i: int) -> bool:
    return i % N == K - 1


SAME_FLOOR = 1614  # sources the two work out alike; raise it as the standard modules move to Da Ponte

CORE = """module core {
    record Link { length: Length; mass: Mass; }
    enum Shape { circle(r: Length), square(side: Length), dot }
    frame world;
    frame tool;
    fn area(s: Shape) -> Area = match s {
        Shape.circle(r) => 3.14159 * r * r,
        Shape.square(side) => side * side,
        Shape.dot => 0 mm * 0 mm,
    };
    fn fact(n: Int) -> Int {
        var r = 1;
        for k in 1..(n + 1) { r = r * k; }
        return r;
    }
    export const a = 3;
    export const big = 1234567 * 1000;
    export const width = 40 mm ± 0.1 mm;
    export const height = 20 mm + 0.2 mm - 0.1 mm tol;
    export const area_wh = width * height;
    export const ratio = width / height;
    export const s = sin(30 deg);
    export const words = "hello" + " " + text(2.5 * a, digits: 2);
    export const m = ["a": 1, "b": 2];
    export const dt = 30 degC - 20 degC;
    export const torque_val = 3 N * 2 [m];
    export const link = Link(length: 300 mm ± 0.5 mm, mass: 1.2 kg);
    export const longer = Link(link, length: 400 mm);
    export const areas = [area(x) for x in [Shape.circle(r: 2 mm), Shape.square(side: 3 mm), Shape.dot]];
    export const f10 = fact(10);
    export const evens = [k * 2 for k in 0..5 if k % 2 == 0];
    export const parts = split("a,b,c", ",");
    export const p = point(x: 100 mm, y: 20 mm ± 0.1 mm, z: 0 mm, frame: world);
    export const gap = distance(p, point(x: 10 mm, y: 0 mm, z: 5 mm, frame: world));
    export const tf = transform(from: tool, to: world, rotation: rot_z(90 deg), translation: vector(x: 1 mm, y: 2 mm, z: 3 mm, frame: world));
    export const moved = tf.apply(point(x: 1 mm, y: 0 mm, z: 0 mm, frame: tool));
    export const back = tf.inverse();
}
"""


NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def agree(native_out: str, python_out: str) -> str:
    """What the native evaluator printed, with each number Python printed in its place when the two differ only in
    rounding noise: the same text around them, and each number within 1e-9 of the largest number on its line. A
    value that is zero in exact arithmetic (a residual, an off-diagonal inertia) comes out as noise of a few 1e-20,
    and which noise depends on the processor, so it is not compared digit by digit."""
    a, b = native_out.split("\n"), python_out.split("\n")
    if len(a) != len(b):
        return native_out
    lines = []
    for x, y in zip(a, b):
        if x == y or NUMBER.sub("#", x) != NUMBER.sub("#", y):
            lines.append(x)
            continue
        nx, ny = [float(m) for m in NUMBER.findall(x)], [float(m) for m in NUMBER.findall(y)]
        scale = max([abs(v) for v in nx + ny] + [1e-300])
        lines.append(y if all(abs(u - v) <= 1e-9 * scale for u, v in zip(nx, ny)) else x)
    return "\n".join(lines)


# examples that mesh spline faces for FEA: each compiler hands Gmsh a STEP file written by its own Open CASCADE
# (CadQuery's 7.9, Gmsh's 7.8), whose B-spline faces agree to the last bit or two but mesh a little differently
# (the turbojet's lofted, filleted blade: 15098 against 15044 elements), so the results agree to a fraction of a
# percent, well inside the studies' own convergence tolerance, rather than to rounding noise
KERNEL_MESHED = {"turbojet.dp": 0.005}


def _turbojet_analysis():
    from test_turbojet import analysis
    return analysis()


SHOP_CUT = {"turbojet.dp": _turbojet_analysis}


def agree_meshed(native_out: str, python_out: str, rel: float) -> str:
    """agree(), but each number within rel of its counterpart (relative to the larger of the two)."""
    a, b = agree(native_out, python_out).split("\n"), python_out.split("\n")
    if len(a) != len(b):
        return native_out
    lines = []
    for x, y in zip(a, b):
        if x == y or NUMBER.sub("#", x) != NUMBER.sub("#", y):
            lines.append(x)
            continue
        nx, ny = [float(m) for m in NUMBER.findall(x)], [float(m) for m in NUMBER.findall(y)]
        lines.append(y if all(abs(u - v) <= rel * max(abs(u), abs(v)) for u, v in zip(nx, ny)) else x)
    return "\n".join(lines)


def python_eval(path: Path) -> tuple:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli_main(["eval", str(path)])
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


def error_code(text: str) -> str:
    """The code of the first diagnostic in Python's rendering (error[CODE]: ...) or the native one (CODE START ...)."""
    for line in text.splitlines():
        if line.startswith("error["):
            return line[6:line.index("]")]
        if line and line.split()[0].isupper() and not line.startswith("@"):
            return line.split()[0]
        if line.startswith("@"):
            return line.split()[1]
    return ""


# files meshed by Open CASCADE, which differs between Gmsh's (7.8) and CadQuery's (7.9): compared by name, not bytes
# (metadata first: compared by neither); G-code is sliced from the STL; a 3MF by its metadata and its mesh's points
MESHED = (".json", ".stl", ".step", ".gcode", ".3mf")
TEXTS = (".vlog", ".csv", ".md", ".txt", ".xml", ".sdf", ".urdf", ".nc", ".h", ".hpp", ".cpp", ".java")  # read as text, numbers within noise


def three_mf(path):
    """A 3MF's files with its mesh taken out, the mesh's points and how many triangles it has."""
    import zipfile

    with zipfile.ZipFile(path) as z:
        files = {n: z.read(n).decode("utf-8") for n in sorted(z.namelist())}
    model = files["3D/3dmodel.model"]
    mesh = model[model.index("<mesh>"):model.index("</mesh>")]
    points = [tuple(map(float, m)) for m in re.findall(r'x="([^"]+)" y="([^"]+)" z="([^"]+)"', mesh)]
    files["3D/3dmodel.model"] = model.replace(mesh, "")
    return files, points, mesh.count("<triangle ")


@unittest.skipUnless(shutil.which("g++"), "needs g++")
class EvaluatorInDaPonte(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        native.compiler()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        if N > 1 and self._testMethodName not in DEALT:
            whole = sorted(n for n in dir(type(self)) if n.startswith("test_") and n not in DEALT)
            if not mine(whole.index(self._testMethodName) + len(DEALT)):
                self.skipTest(f"share {PART} runs other tests")

    def test_the_core_language(self):
        f = self.dir / "core.dp"
        f.write_text(CORE, encoding="utf-8")
        code, out, err = python_eval(f)
        got = native.evaluate(f)
        self.assertEqual(code, 0, err)
        self.assertEqual(got.code, 0, got.errors)
        self.assertEqual(agree(got.out, out), out)
        self.assertRegex(out, r"area_wh += 800 mm\^2 \+10/-6 mm\^2")
        self.assertIn("contributors (rss share): height 90.0%, width 10.0%", out)

    def skip_lacking(self, f):
        lacking = missing(f.read_text(encoding="utf-8"))
        if lacking:
            self.skipTest(said(lacking))

    def skip_unset(self, got):
        """A source whose module calls a C library this computer has not set up (`daponte setup gmsh`, `lapack`...)
        is not evaluated by Da Ponte: that is the computer, not a mistake, so it is skipped."""
        if got.code == 3 and "set up for Da Ponte" in got.errors:
            self.skipTest(got.errors.strip().splitlines()[-1])

    def test_the_standard_modules_written_out_in_daponte(self):
        """std.mechanics, kinematics, motion, dynamics, arm, parallel, driver, device, teleop, ik, test,
        control, cad, material, assembly, electrical, spatial values, map, navigate, fleet, signal, vision and task
        (compiler/src/mechanics.dp ...): every operation each source uses, with tolerances carried through
        forward kinematics, the solvers' answers, seeded sampling, and their failures (errors/: the same error)."""
        for i, f in enumerate(sorted(STD_SOURCES.glob("*.dp"))):
            if not mine(i):
                continue
            with self.subTest(source=f.name):
                self.skip_lacking(f)
                if f.name in FOLLOWS_THE_MESH and helpers.meshes_alike():
                    self.skipTest(helpers.meshes_alike())
                code, out, err = python_eval(f)
                got = native.evaluate(f)
                self.skip_unset(got)
                self.assertEqual(code, 0, err)
                self.assertEqual(got.code, 0, got.errors)
                self.assertEqual(agree(got.out, out), out)
        for i, f in enumerate(sorted((STD_SOURCES / "errors").glob("*.dp"))):
            if not mine(i + 1):
                continue
            with self.subTest(source="errors/" + f.name):
                self.skip_lacking(f)
                code, out, err = python_eval(f)
                got = native.evaluate(f)
                self.skip_unset(got)
                self.assertNotEqual(code, 0, out)
                self.assertIn(got.code, (1, 5), got.errors)  # 5: stopped by the checker, its diagnostics rendered
                self.assertEqual(error_code(got.errors), error_code(err))

    def test_an_error_is_the_same_error(self):
        f = self.dir / "bad.dp"
        f.write_text("module bad {\n    export const zero = 0 mm;\n    export const x = 5 mm / zero;\n}\n", encoding="utf-8")
        got = native.evaluate(f)
        self.assertEqual(got.code, 1)
        self.assertEqual(got.errors.strip(), "NUMERIC_DIVISION_BY_ZERO 64 75 division by zero")

    def test_a_drafted_spline_outline_is_worked_out_as_python_does(self):
        """Once refused (NOT_EVALUATED): the evaluator in Da Ponte now drafts a spline outline through Gmsh as Python does."""
        if native.cad_worker() is None or importlib.util.find_spec("cadquery") is None:
            self.skipTest("needs Gmsh and Open CASCADE set up for Da Ponte, and CadQuery for the Python evaluator it is compared with")
        f = self.dir / "leaf.dp"
        f.write_text("module t {\nexport @cad module parts {\n    import std.cad as cad;\n"
                     "    export const leaf = cad.extrude(cad.outline(start: [0 mm, 0 mm], segments: [cad.line([40 mm, 0 mm]),\n"
                     "        cad.spline([50 mm, 15 mm], through: [[48 mm, 5 mm]]), cad.line([0 mm, 20 mm])]), 3 mm, draft: 5 deg);\n}\n}\n",
                     encoding="utf-8")
        got = native.evaluate(f)
        self.assertEqual(got.code, 0, got.errors)
        self.assertIn("parts.leaf = Part(volume 2.4891", got.out)
        self.assertIn("size 50.15", got.out)

    def test_daponte_eval_uses_the_evaluator_in_daponte(self):
        """`daponte eval` prints what the evaluator written in Da Ponte prints (item 178m); --python asks for Python's."""
        import os
        from unittest import mock

        f = self.dir / "core_default.dp"
        f.write_text(CORE, encoding="utf-8")
        _, want, _ = python_eval(f)
        calls = []
        real = native.evaluate

        def spy(*a, **k):
            calls.append(a[0])
            return real(*a, **k)

        for argv, used in ((["eval", str(f)], 1), (["eval", "--python", str(f)], 0)):
            calls.clear()
            out = io.StringIO()
            with mock.patch.dict(os.environ, {"DAPONTE_EVAL": ""}), mock.patch.object(native, "evaluate", spy), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = cli_main(argv)
            self.assertEqual(code, 0)
            self.assertEqual(len(calls), used, argv)
            self.assertEqual(out.getvalue(), want)

    def test_daponte_test_uses_the_evaluator_in_daponte(self):
        """`daponte test` works each test out with the evaluator written in Da Ponte and reports as Python does."""
        import os
        from unittest import mock

        for name in ("arm_reach_tests.dp", "water_bottle.dp"):
            f = ROOT / "examples" / name
            shown = []
            for argv in (["test", "-v", str(f)], ["test", "-v", "--python", str(f)]):
                out = io.StringIO()
                with mock.patch.dict(os.environ, {"DAPONTE_EVAL": ""}), contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(io.StringIO()):
                    code = cli_main(argv)
                shown.append((code, out.getvalue()))
            with self.subTest(example=name):
                self.assertEqual(shown[0], shown[1])
                if not missing(f.read_text(encoding="utf-8")):  # without its backend both stop at the check
                    self.assertIn("PASS", shown[0][1])
        got = native.tests(ROOT / "examples" / "arm_reach_tests.dp")
        self.assertEqual(got.code, 0, got.errors)
        self.assertIn("@@test pass checks.tool_x_on_target", got.out)

    def test_daponte_build_writes_parts_in_daponte(self):
        """`daponte build` has the evaluator written in Da Ponte write a part's STL and STEP (item 178i): it says the same,
        the STEP files are the same but for their header, the translator named and the sign of a zero, and the STL meshes the same solid
        (Open CASCADE 7.8 inside Gmsh meshes curves with other triangles than CadQuery's 7.9, so the triangles are
        compared by count, box and enclosed volume)."""
        import os
        import re
        import struct
        from unittest import mock

        if native.mesh_worker() is None or native.cad_worker() is None or importlib.util.find_spec("cadquery") is None:
            self.skipTest("needs Gmsh and Open CASCADE set up for Da Ponte, and CadQuery for the Python evaluator it is compared with")
        src = self.dir / "built" / "parts.dp"
        src.parent.mkdir()
        src.write_text("module t {\nexport @cad module parts {\n    import std.cad as cad;\n"
                       "    export const tray = cad.pocket(cad.extrude(cad.rect(40 mm, 30 mm), 10 mm), cad.rect(20 mm, 10 mm), "
                       "name: \"tray\", depth: 4 mm);\n"
                       "    export const rounded = cad.fillet(cad.box(size: [30 mm, 20 mm, 10 mm]), edges: \"vertical\", "
                       "radius: 3 mm);\n}\n}\n", encoding="utf-8")
        calls, real, said = [], native.evaluate, []

        def spy(*a, **k):  # the whole build is the native compiler's (item 178m)
            got = real(*a, **k)
            if k.get("mode") == "--make":
                calls.append(got.code)
            return got

        for argv, env in ((["build", str(src), "--out", str(self.dir / "built" / "vy")], ""),
                          (["build", "--python", str(src), "--out", str(self.dir / "built" / "py")], "python")):
            out = io.StringIO()
            with mock.patch.dict(os.environ, {"DAPONTE_EVAL": env}), mock.patch.object(native, "evaluate", spy), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli_main(argv), 0)
            said.append(out.getvalue().replace("\\vy\\", "\\").replace("/vy/", "/").replace("\\py\\", "\\").replace("/py/", "/"))
        self.assertEqual(calls, [0])
        self.assertEqual(said[0], said[1])

        def step(p):
            text = p.read_text(encoding="utf-8")
            body = re.sub(r"Open CASCADE STEP translator [0-9.]+ [0-9]+", "Open CASCADE STEP translator",
                          text[text.index("DATA;"):])  # the version, and how many files this process wrote
            return re.sub(r"([(,])-0\.([,)])", r"\g<1>0.\g<2>", re.sub(r"([(,])-0\.([,)])", r"\g<1>0.\g<2>", body))

        def stl(p):
            d = p.read_bytes()
            n = struct.unpack("<I", d[80:84])[0]
            pts, vol = [], 0.0
            for k in range(n):
                t = struct.unpack("<12fH", d[84 + 50 * k:134 + 50 * k])
                a, b, c = t[3:6], t[6:9], t[9:12]
                pts += [a, b, c]
                vol += (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0])
                        + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6
            box = [round(f(p[i] for p in pts), 4) for f in (min, max) for i in range(3)]
            return n, box, vol

        for name in ("parts_tray", "parts_rounded"):
            vy, py = self.dir / "built" / "vy", self.dir / "built" / "py"
            self.assertEqual(step(vy / f"{name}.step"), step(py / f"{name}.step"), name)
            (n1, b1, v1), (n2, b2, v2) = stl(vy / f"{name}.stl"), stl(py / f"{name}.stl")
            self.assertEqual((n1, b1), (n2, b2), name)
            self.assertAlmostEqual(v1 / v2, 1.0, places=9)

    def test_daponte_build_writes_robots_jobs_and_lists_in_daponte(self):
        """`daponte build` has the evaluator written in Da Ponte write a robot's MuJoCo model, URDF and SDF, a kinematic
        tree's MuJoCo model and SDF, a CNC job's G-code and setup sheet (milled, and turned by std.lathe), a bill of materials, a ROS 2 package and the
        Java of FTC and FRC robots (item 178i): it says the same as Python and writes the same bytes."""
        import os
        from unittest import mock

        if native.cad_worker() is None or importlib.util.find_spec("cadquery") is None:
            self.skipTest("needs Gmsh set up for Da Ponte, and CadQuery for the Python evaluator it is compared with")
        listed = self.dir / "listed.dp"  # a bill of materials (a file's exports are built by what they are)
        listed.write_text(
            'module listed {\n    import std.bom as bom;\n    export const parts = bom.list(name: "arm", items: [\n'
            '        bom.item("Servo, 270 deg", count: 3, each: 15, source: "shop", driver: "pwm_servo"),\n'
            '        bom.item("608 bearing", count: 8, each: 0.4, driver: "none"),\n'
            '        bom.item("M3 screw", count: 40, each: 0.05, note: "DIN 912")]);\n}\n', encoding="utf-8")
        builds = [["build", str(ROOT / "examples" / "plate_with_hole.dp")],
                  ["build", "--format", "3mf", str(ROOT / "examples" / "plate_with_hole.dp")],
                  ["build", str(ROOT / "examples" / "industrial_arms.dp")],
                  ["build", str(listed)],
                  ["build", str(ROOT / "examples" / "spider.dp")],
                  ["build", str(ROOT / "examples" / "spider_film" / "src" / "spider.dp")],  # a walk's recording (kin.walk)
                  ["build", str(ROOT / "examples" / "lathe_spindle.dp")],  # std.lathe, written in Da Ponte: the same G-code
                  ["build", str(ROOT / "examples" / "ftc_robot.dp")],
                  ["build", str(ROOT / "examples" / "frc_robot.dp")],
                  ["build", str(ROOT / "examples" / "can_arm.dp")],
                  ["build", str(ROOT / "examples" / "quadcopter.dp")],
                  ["build", str(ROOT / "examples" / "quadruped_pico.dp")],
                  ["build", str(ROOT / "examples" / "scara_uno.dp")],
                  ["build", str(STD_SOURCES / "firmware_engine.dp")],
                  ["build", str(STD_SOURCES / "schematic_system.dp")],
                  ["build", str(STD_SOURCES / "visualize.dp")],
                  ["build", str(STD_SOURCES / "sim.dp")],
                  ["build", str(STD_SOURCES / "board.dp")],
                  ["build", str(STD_SOURCES / "board_from_schematic.dp")],
                  ["build", str(STD_SOURCES / "board_layers.dp")],  # four layers, a pour, a blind via, parts on the bottom
                  ["build", str(STD_SOURCES / "board_bottom_schematic.dp")],
                  ["build", str(STD_SOURCES / "print3d.dp")],
                  ["build", str(STD_SOURCES / "lpbf.dp")],  # std.lpbf, written in Da Ponte: the same build sheet
                  ["build", str(STD_SOURCES / "mill3d.dp")],  # std.mill3d: a block and a rotary bar, the same G-code
                  ["build", str(STD_SOURCES / "drawing.dp")],
                  ["build", str(STD_SOURCES / "blueprint.dp")],
                  ["build", str(STD_SOURCES / "blueprint_tapped.dp")],
                  ["build", str(STD_SOURCES / "assembly_drawing.dp")],
                  ["build", str(STD_SOURCES / "wiring_map.dp")],
                  ["build", str(STD_SOURCES / "assembly_build.dp")],
                  ["build", str(STD_SOURCES / "fea_topology.dp")]]
        made, real = [], native.evaluate

        def spy(*a, **k):  # each build is the native compiler's whole (item 178m): none left to Python
            got = real(*a, **k)
            if k.get("mode") == "--make":
                made.append(got.code)
            return got

        skipped = 0
        for k, argv in enumerate(builds):
            if missing(Path(argv[-1]).read_text(encoding="utf-8")):
                skipped += 1
                continue  # a tool this computer lacks (the runner names such skips for the examples themselves)
            said = []
            for way, env in (("vy", ""), ("py", "python")):
                out, errors = io.StringIO(), io.StringIO()
                folder = self.dir / f"b{k}" / way
                args = argv[:1] + (["--python"] if env else []) + argv[1:] + ["--out", str(folder), "--clean"]
                with mock.patch.dict(os.environ, {"DAPONTE_EVAL": env}), mock.patch.object(native, "evaluate", spy), \
                        contextlib.redirect_stdout(out), contextlib.redirect_stderr(errors):
                    code = cli_main(args)
                self.assertEqual(code, 0, (argv, way, errors.getvalue()[-3000:]))
                said.append(out.getvalue().replace(str(folder), "OUT"))
            self.assertEqual(said[0], said[1], argv)
            vy, py = self.dir / f"b{k}" / "vy", self.dir / f"b{k}" / "py"
            names = sorted(str(p.relative_to(py)) for p in py.rglob("*") if p.is_file() and p.suffix not in MESHED)
            self.assertEqual(names, sorted(str(p.relative_to(vy)) for p in vy.rglob("*") if p.is_file() and p.suffix not in MESHED))
            # Ubuntu's Open CASCADE splits this part's curved top into other triangles than CadQuery's does, so the first
            # cut starts elsewhere: what the build says of the job is compared above, the G-code's bytes are not there
            loose = {".nc"} if sys.platform.startswith("linux") and Path(argv[-1]).name in FOLLOWS_THE_MESH else set()
            for name in [n for n in names if Path(n).suffix not in loose]:
                if Path(name).suffix in SHEETS:
                    same_sheet(self, (vy / name).read_bytes(), (py / name).read_bytes(), name)
                else:
                    a, b = (vy / name).read_bytes(), (py / name).read_bytes()
                    if a != b and Path(name).suffix in TEXTS:  # rounding noise, as in what is printed (agree)
                        a, b = agree(a.decode("utf-8"), b.decode("utf-8")).encode("utf-8"), b
                    self.assertEqual(a, b, name)
            meshed = sorted(str(p.relative_to(py)) for p in py.rglob("*") if p.is_file() and p.suffix in MESHED[1:])
            self.assertEqual(meshed, sorted(str(p.relative_to(vy)) for p in vy.rglob("*") if p.is_file() and p.suffix in MESHED[1:]))
            for name in meshed:  # an assembly's STEP reads back the same: its parts, instances, placements and colours
                if name.endswith(".step") and b"NEXT_ASSEMBLY_USAGE_OCCURRENCE" in (py / name).read_bytes():
                    self.assertEqual(assembly_tree(vy / name), assembly_tree(py / name), name)
                if name.endswith(".3mf"):
                    (s1, p1, n1), (s2, p2, n2) = three_mf(vy / name), three_mf(py / name)
                    self.assertEqual((s1, len(p1), n1), (s2, len(p2), n2), name)
                    self.assertLess(max(abs(x - y) for a, b in zip(p1, p2) for x, y in zip(a, b)), 1e-9, name)
        self.assertEqual(made, [0] * (len(builds) - skipped))

    def test_a_firmware_target_is_built_in_daponte(self):
        """`daponte build --target NAME` of a firmware module has the back end written in Da Ponte write its header, the
        runtime and the messages' words (item 178i), as cli._write_firmware writes them."""
        import os
        from unittest import mock

        root = self.dir / "fwproj"
        (root / "src").mkdir(parents=True, exist_ok=True)
        (root / "daponte.toml").write_text('[package]\nname = "bot"\nversion = "0.1.0"\nedition = "robotics-1"\nentry = "src/main.dp"\n\n'
                                         '[targets.fw]\nkind = "firmware"\nexport = "control"\n', encoding="utf-8")
        (root / "src" / "main.dp").write_text(
            "module main {\n    export module control {\n"
            "        record Gains { kp: Scalar; kd: Scalar; }\n"
            "        export const gains = Gains(kp: 2.0, kd: 0.1);\n"
            "        export const limit = 1.5 N;\n"
            "        export fn torque(err: Scalar, rate: Scalar) -> Scalar = gains.kp * err - gains.kd * rate;\n"
            '        export fn status(ok: Bool) -> Text = if ok { "ready" } else { "fault: over current" };\n'
            '        export const table: Map<Text, Scalar> = ["a": 1.0, "b": 2.0];  // host only\n'
            "        export module inner {\n"
            "            export fn clamp(x: Scalar) -> Scalar = if x > 1.0 { 1.0 } else if x < -1.0 { -1.0 } else { x };\n"
            "        }\n    }\n}\n", encoding="utf-8")
        calls, real = [], native.evaluate

        def spy(*a, **k):
            got = real(*a, **k)
            if k.get("mode") == "--make":
                calls.append(got.code)
            return got

        said = []
        for way, env in (("vy", ""), ("py", "python")):
            out = io.StringIO()
            folder = self.dir / "fw" / way
            args = ["build", str(root), "--target", "fw"] + (["--python"] if env else []) + ["--out", str(folder), "--clean"]
            with mock.patch.dict(os.environ, {"DAPONTE_EVAL": env}), mock.patch.object(native, "evaluate", spy), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli_main(args), 0)
            said.append(out.getvalue().replace(str(folder), "OUT"))
        self.assertEqual(said[0], said[1])
        self.assertEqual(calls, [0])  # the firmware built by the compiler written in Da Ponte, not left to Python
        vy, py = self.dir / "fw" / "vy", self.dir / "fw" / "py"
        names = sorted(p.name for p in py.iterdir() if p.is_file() and not p.name.endswith(".meta.json") and not p.name.startswith("."))
        self.assertEqual(names, ["daponte_runtime.hpp", "fw.hpp", "fw.messages.json"])
        for name in names:
            self.assertEqual((vy / name).read_text(encoding="utf-8"), (py / name).read_text(encoding="utf-8"), name)

    def test_solidworks_files_are_made_from_daponte(self):
        """`daponte build --format solidworks` with the evaluator in Da Ponte: a part is opened in SolidWorks and saved as
        a .SLDPRT, and a blueprint and a drawing set become .SLDDRW drawings from the sheets Da Ponte drew (one DXF
        layout a sheet, read back sheet by sheet), saying what Python says of each."""
        import os
        from unittest import mock

        from daponte import solidworks

        if not solidworks.available():
            self.skipTest("needs SolidWorks")
        if native.mesh_worker() is None or native.cad_worker() is None or importlib.util.find_spec("cadquery") is None:
            self.skipTest("needs Gmsh and Open CASCADE set up for Da Ponte, and CadQuery for the Python evaluator it is compared with")
        src = self.dir / "sw" / "parts.dp"
        src.parent.mkdir()
        src.write_text("module t {\nexport @cad module parts {\n    import std.cad as cad;\n"
                       "    export const plate = cad.hole(cad.box([60 mm, 40 mm, 8 mm]), x: 10 mm, y: 0 mm, diameter: 8 mm, name: \"bore\");\n"
                       "    export const block = cad.box([120 mm, 30 mm, 20 mm]);\n}\n"
                       "export @cad module sheets {\n    import std.drawing as drw;\n"
                       "    export const p = drw.blueprint(parts.plate, name: \"plate\", title: \"Plate\", material: \"6061-T6\");\n"
                       "    export const b = drw.blueprint(parts.block, name: \"block\", title: \"Block\", sheet: \"A3\");\n"
                       "    export const set = drw.drawing_set([p, b], name: \"pair\", title: \"Pair\");\n}\n}\n", encoding="utf-8")
        said = []
        for way, env in (("vy", ""), ("py", "python")):
            out = io.StringIO()
            folder = self.dir / "sw" / way
            args = ["build", str(src), "--format", "solidworks"] + (["--python"] if env else []) + ["--out", str(folder)]
            with mock.patch.dict(os.environ, {"DAPONTE_EVAL": env}), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli_main(args), 0)
            said.append(sorted(out.getvalue().replace(str(folder.resolve()), "OUT").replace(str(folder), "OUT").splitlines()))
        self.assertEqual(said[0], said[1])
        vy = self.dir / "sw" / "vy"
        for name in ("plate.SLDDRW", "block.SLDDRW", "pair.SLDDRW"):
            self.assertTrue((vy / name).exists(), name)
        self.assertFalse(any(vy.glob("*.sheets.dxf")))

    def test_every_example(self):
        """Each example file prints the same from both evaluators, or is refused by name."""
        for i, f in enumerate(sorted((ROOT / "examples").glob("*.dp"))):
            if not mine(i) or f.name == "mistakes.dp" or not check_file(str(f)).ok:
                continue
            with self.subTest(example=f.name):
                if f.name in SHOP_CUT:  # its shop takes each evaluator hours: run_all and test_turbojet run it natively,
                    cut = self.dir / f.name  # and the fixtures compare the same planners (tests/fixtures/eval_std)
                    cut.write_text(SHOP_CUT[f.name](), encoding="utf-8", newline="\n")
                    f = cut
                got = native.evaluate(f)
                if got.code == 3:
                    continue
                code, out, err = python_eval(f)
                same = agree_meshed(got.out, out, KERNEL_MESHED[f.name]) if f.name in KERNEL_MESHED else agree(got.out, out)
                self.assertEqual((got.code, same), (code, out), got.errors or err)

    def test_every_source_of_the_test_suite(self):
        sources = gzip.decompress(CORPUS.read_bytes()).decode("utf-8").split(SEP)
        folder = self.dir / "corpus"
        folder.mkdir()
        same, refused, lacking, wrong = 0, 0, 0, []
        for k, src in enumerate(sources):
            f = folder / f"s{k:04d}.dp"
            f.write_bytes(src.encode("utf-8"))
            if not check_file(str(f)).ok:
                lacking += bool(missing(src))  # checks on a computer with every tool, so it counts toward the floor there
                continue
            got = native.evaluate(f)
            if got.code == 3:
                refused += 1
                continue
            code, out, err = python_eval(f)
            if code == 0 and got.code == 0 and out == agree(got.out, out):
                same += 1
            elif code != 0 and got.code != 0 and error_code(err) == error_code(got.errors):
                same += 1
            else:
                wrong.append(f"s{k:04d}: python {code} {error_code(err)!r}, daponte {got.code} {error_code(got.errors)!r}")
        self.assertEqual(wrong, [], f"{len(wrong)} differ")
        self.assertGreaterEqual(same + lacking, SAME_FLOOR, f"{same} the same, {lacking} need tools not here, {refused} not worked out yet")


if __name__ == "__main__":
    unittest.main()
