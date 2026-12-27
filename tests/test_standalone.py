"""Da Ponte on its own (roadmap item 180): the folder tools/make_dist.py lays out runs every command with no Python on
the computer, and says what the Python command line says."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
EXE = "daponte.exe" if sys.platform == "win32" else "daponte"


def without_python(shims: Path) -> dict:
    """The environment with Python taken away and none of the variables the Python command line sets. On Windows
    each folder with a Python in it leaves the PATH; elsewhere the system's own Python shares /usr/bin with g++, so
    a folder first on the PATH holds a python and python3 that refuse to run, and the running Python's folder goes."""
    env = {k: v for k, v in os.environ.items() if k not in ("DAPONTE_BACKENDS", "DAPONTE_EVAL", "DAPONTE_RUN", "PYTHONPATH")}
    sep = os.pathsep
    ours = Path(sys.executable).resolve().parent
    if sys.platform == "win32":
        keep = [d for d in env.get("PATH", "").split(sep)
                if d and not any((Path(d) / n).exists() for n in ("python.exe", "python3", "python", "py.exe"))]
    else:
        shims.mkdir(parents=True, exist_ok=True)
        for name in ("python", "python3"):
            f = shims / name
            f.write_text("#!/bin/sh\necho 'Python was asked for' >&2\nexit 127\n", encoding="utf-8")
            f.chmod(0o755)
        keep = [str(shims)] + [d for d in env.get("PATH", "").split(sep) if d and Path(d).resolve() != ours]
    env["PATH"] = sep.join(keep)
    return env


@unittest.skipUnless(shutil.which("g++"), "needs g++ to build the compiler written in Da Ponte")
class Standalone(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.dist = cls.tmp / "daponte"
        built = subprocess.run([sys.executable, str(ROOT / "tools" / "make_dist.py"), str(cls.dist)],
                               capture_output=True, text=True, encoding="utf-8")
        assert built.returncode == 0, built.stderr
        cls.home = cls.tmp / "home"  # its own Da Ponte home: built programs and fetched libraries go there
        cls.env = without_python(cls.tmp / "no-python")
        cls.env["DAPONTE_HOME"] = str(cls.home)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def standalone(self, *args, cwd=ROOT, stdin=None):
        p = subprocess.run([str(self.dist / EXE), *args], capture_output=True, cwd=cwd, env=self.env, input=stdin)
        return p.returncode, p.stdout.decode("utf-8").replace("\r\n", "\n"), p.stderr.decode("utf-8").replace("\r\n", "\n")

    def python(self, *args, cwd=ROOT):
        env = {k: v for k, v in os.environ.items() if k not in ("DAPONTE_EVAL", "DAPONTE_RUN")}
        env["PYTHONPATH"] = str(ROOT / "src")
        p = subprocess.run([sys.executable, "-m", "daponte", *args], capture_output=True, cwd=cwd, env=env)
        return p.returncode, p.stdout.decode("utf-8").replace("\r\n", "\n"), p.stderr.decode("utf-8").replace("\r\n", "\n")

    def same(self, *args, cwd=ROOT):
        self.assertEqual(self.standalone(*args, cwd=cwd), self.python(*args, cwd=cwd), args)

    def test_no_python_is_on_the_path(self):
        for name in ("python", "python3"):
            found = shutil.which(name, path=self.env["PATH"])
            if found is not None:  # only the stand-in that refuses to run
                self.assertEqual(Path(found).parent, self.tmp / "no-python")

    def test_version_and_help(self):
        from daponte import __version__

        code, out, _ = self.standalone("--version")
        self.assertEqual((code, out), (0, f"daponte {__version__} (spec revision 1.0)\n"))
        code, out, _ = self.standalone("--help")
        self.assertEqual(code, 0)
        for cmd in ("check", "eval", "run", "build", "test", "fmt", "lsp", "setup"):
            self.assertIn(f"  {cmd} ", out)
        code, out, _ = self.standalone("eval", "--help")
        self.assertEqual(code, 0)
        self.assertIn("--monte-carlo", out)
        code, _, err = self.standalone("eval", "--nonsense")
        self.assertEqual(code, 2)
        self.assertIn("unrecognized arguments: --nonsense", err)
        code, _, err = self.standalone("eval", "--python", "examples/frames.dp")
        self.assertEqual(code, 2)
        self.assertIn("no Python", err)

    def test_check_and_eval(self):
        for f in ("examples/frames.dp", "examples/controller_math.dp", "examples/mistakes.dp", "examples/dyson_swarm.dp"):
            with self.subTest(f):
                self.same("check", f)
                self.same("eval", f)
        self.same("eval", "examples/robot_math")
        self.same("eval", "--all", "examples/frames.dp")
        self.same("check", "nowhere.dp")
        self.same("eval", "examples")  # a folder with no daponte.toml

    def test_check_from_the_standard_input(self):
        src = b"module t {\n    export const x = 2 mm + 3 s;\n}\n"
        got = self.standalone("check", "-", "--name", "piped.dp", stdin=src)
        self.assertEqual(got[0], 1)
        self.assertIn("piped.dp", got[2])
        self.assertIn("UNIT_MISMATCH", got[2])

    def test_explain_annotations_targets(self):
        self.same("explain", "UNIT_MISMATCH")
        self.same("targets", "examples/robot_math")
        code, out, _ = self.standalone("annotations")
        self.assertEqual(code, 0)
        self.assertIn("@mechanics", out)

    def test_tests_and_fmt(self):
        self.same("test", "examples/arm_reach_tests.dp")
        self.same("test", "examples/robot_math")
        self.same("fmt", "--check", "examples/frames.dp")
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "messy.dp"
            f.write_text("module m {\n  export const a=1 mm;\n}\n", encoding="utf-8")
            code, out, _ = self.standalone("fmt", str(f))
            self.assertEqual((code, out), (0, f"formatted {f}\n1 of 1 file(s) reformatted\n"))
            self.assertEqual(f.read_text(encoding="utf-8"), "module m {\n    export const a = 1 mm;\n}\n")

    def test_cad_after_setting_up_gmsh(self):
        """What someone who downloaded Da Ponte does first for CAD: fetch Gmsh, then work out a part. The Linux downloads
        from 0.7.0 to 0.8.1 came without the CAD worker, and only a note in the build said so."""
        if not (self.dist / "workers" / ("cadwork" + Path(EXE).suffix)).is_file():
            self.skipTest("the CAD worker is not built here (a release's build fails without it: make_dist.py --complete)")
        code, out, err = self.standalone("setup", "gmsh")
        if code != 0 and "download" in err + out:
            self.skipTest("Gmsh could not be downloaded: " + (err + out).strip().splitlines()[-1])
        self.assertEqual(code, 0, err + out)
        part = self.tmp / "plate.dp"
        part.write_text("""module plate {
    export @cad module parts {
        import std.cad as cad;
        const drawn = cad.hole(cad.box(size: [40 mm, 20 mm, 5 mm]), x: 0 mm, y: 0 mm, diameter: 6 mm, name: "bolt");
        export const volume = cad.volume(drawn);
    }
}
""", encoding="utf-8")
        code, out, err = self.standalone("eval", str(part))
        self.assertEqual(code, 0, err)
        self.assertRegex(out, r"parts\.volume = 3\.8586\d* cm\^3")

    def test_a_program_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "greet.dp"
            f.write_text('module greet {\n    import std.io as io;\n    export fn main(args: Array<Text>) -> Int {\n'
                         '        io.print("hello " + join(args, ","));\n        return 3;\n    }\n}\n', encoding="utf-8")
            code, out, err = self.standalone("run", str(f), "a", "b c")
            self.assertEqual((code, out), (3, "hello a,b c\n"), err)
            code, out, err = self.standalone("run", str(f), "again")  # built once, then kept
            self.assertEqual((code, out), (3, "hello again\n"), err)

    def test_check_as_json(self):
        """`daponte check --format json`, for editors and scripts: a unit mistake with the place it concerns, a
        failing constant (evaluated too), a syntax error with a character outside ASCII, a detached doc comment,
        and a clean file."""
        sources = {
            "units.dp": "module u {\n    fn f(x: Int) -> Int = x;\n    const d = f(2 m);\n    const a = 1 m + 2 s;\n}\n",
            "zero.dp": "module z {\n    const b = 3 m / 0 m;\n    const c = sqrt(-1.0);\n}\n",
            "syntax.dp": "module s {\n    const \u00e9 = 2;\n}\n",
            "doc.dp": "module d {\n    const a = 1;\n    /// nothing after it\n}\n",
            "fine.dp": "module f {\n    export const a = 2 mm * 3;\n}\n",
        }
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in sources.items():
                (Path(tmp) / name).write_text(text, encoding="utf-8")
                with self.subTest(source=name):
                    self.same("check", name, "--format", "json", cwd=tmp)
            text = sources["zero.dp"].encode("utf-8")
            got = subprocess.run([str(self.dist / EXE), "check", "-", "--format", "json", "--name", "in.dp"],
                                 capture_output=True, env=self.env, input=text, cwd=tmp)
            env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
            want = subprocess.run([sys.executable, "-m", "daponte", "check", "-", "--format", "json", "--name", "in.dp"],
                                  capture_output=True, env=env, input=text, cwd=tmp)
            self.assertEqual(got.stdout.replace(b"\r\n", b"\n"), want.stdout.replace(b"\r\n", b"\n"))

    def test_a_robot_target_viewed(self):
        """`daponte run --target T --view` writes the robot's MuJoCo model as Python writes it, and (DAPONTE_NO_GUI)
        says how to open it in MuJoCo's viewer instead of opening it."""
        toml = ('[package]\nname = "two"\nversion = "0.1.0"\nedition = "robotics-1"\nentry = "src/arm.dp"\n\n'
                '[targets.arm_model]\nkind = "simulation"\nexport = "robot.arm"\n')
        arm = ("module two {\nframe base;\nexport @mechanics module robot {\n    import std.mechanics as mech;\n"
               "    export const arm = mech.chain(base: base, joints: [\n"
               '        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 50 mm], lower: -90 deg, upper: 90 deg),\n'
               '        mech.revolute("elbow", axis: "y", offset: [200 mm, 0 mm, 0 mm], lower: -120 deg, upper: 120 deg)\n'
               "    ], tool: [150 mm, 0 mm, 0 mm]);\n}\n}\n")
        models = []
        for side in ("standalone", "python"):
            with tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / "src").mkdir()
                (Path(tmp) / "daponte.toml").write_text(toml, encoding="utf-8")
                (Path(tmp) / "src" / "arm.dp").write_text(arm, encoding="utf-8")
                if side == "standalone":
                    env = {**self.env, "DAPONTE_NO_GUI": "1"}
                    p = subprocess.run([str(self.dist / EXE), "run", tmp, "--target", "arm_model", "--view"],
                                       capture_output=True, env=env)
                    self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8"))
                    self.assertIn("view with:", p.stdout.decode("utf-8"))
                else:
                    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "DAPONTE_NO_GUI": "1"}
                    p = subprocess.run([sys.executable, "-m", "daponte", "run", tmp, "--target", "arm_model", "--view"],
                                       capture_output=True, env=env)
                    self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8"))
                found = list((Path(tmp) / "build").glob("*.xml"))
                self.assertEqual([f.name for f in found], ["robot_arm.xml"])
                models.append(found[0].read_text(encoding="utf-8"))
        self.assertIn("<joint", models[0])
        self.assertEqual(models[0], models[1])

    def test_a_system_diagram(self):
        from test_system_diagram import DEVICE, QUAD, with_system

        drawn = with_system(f'sch.system({DEVICE}.pico, name: "quad_system")')
        for text, made in ((drawn, ["quad_system.svg"]), (QUAD, None)):
            with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
                for d in (a, b):
                    (Path(d) / "quad.dp").write_text(text, encoding="utf-8")
                got = self.standalone("diagram", "quad.dp", "--no-open", "--out", "d", cwd=a)
                want = self.python("diagram", "quad.dp", "--no-open", "--out", "d", cwd=b)
                self.assertEqual(got, want)
                for d in (a, b):
                    out = Path(d) / "d"
                    self.assertEqual(sorted(p.name for p in out.iterdir()) if out.exists() else None, made)

    def test_a_new_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, err = self.standalone("init", "arm-kit", cwd=tmp)
            self.assertEqual(code, 0, err)
            pkg = Path(tmp) / "arm-kit"
            self.assertTrue((pkg / "daponte.toml").is_file())
            code, out, err = self.standalone("check", cwd=pkg)
            self.assertEqual(code, 0, err)
            code, out, err = self.standalone("test", cwd=pkg)
            self.assertIn("passed", out)


if __name__ == "__main__":
    unittest.main()
