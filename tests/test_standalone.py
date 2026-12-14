"""Veyra on its own (roadmap item 180): the folder tools/make_dist.py lays out runs every command with no Python on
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
EXE = "veyra.exe" if sys.platform == "win32" else "veyra"


def without_python() -> dict:
    """The environment with Python taken off the PATH and none of the variables the Python command line sets."""
    env = {k: v for k, v in os.environ.items() if k not in ("VEYRA_BACKENDS", "VEYRA_EVAL", "VEYRA_RUN", "PYTHONPATH")}
    sep = os.pathsep
    keep = [d for d in env.get("PATH", "").split(sep)
            if d and not any((Path(d) / n).exists() for n in ("python.exe", "python3", "python", "py.exe"))]
    env["PATH"] = sep.join(keep)
    return env


@unittest.skipUnless(shutil.which("g++"), "needs g++ to build the compiler written in Veyra")
class Standalone(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.dist = cls.tmp / "veyra"
        built = subprocess.run([sys.executable, str(ROOT / "tools" / "make_dist.py"), str(cls.dist)],
                               capture_output=True, text=True, encoding="utf-8")
        assert built.returncode == 0, built.stderr
        cls.home = cls.tmp / "home"  # its own Veyra home: built programs and fetched libraries go there
        cls.env = without_python()
        cls.env["VEYRA_HOME"] = str(cls.home)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def standalone(self, *args, cwd=ROOT, stdin=None):
        p = subprocess.run([str(self.dist / EXE), *args], capture_output=True, cwd=cwd, env=self.env, input=stdin)
        return p.returncode, p.stdout.decode("utf-8").replace("\r\n", "\n"), p.stderr.decode("utf-8").replace("\r\n", "\n")

    def python(self, *args, cwd=ROOT):
        env = {k: v for k, v in os.environ.items() if k not in ("VEYRA_EVAL", "VEYRA_RUN")}
        env["PYTHONPATH"] = str(ROOT / "src")
        p = subprocess.run([sys.executable, "-m", "veyra", *args], capture_output=True, cwd=cwd, env=env)
        return p.returncode, p.stdout.decode("utf-8").replace("\r\n", "\n"), p.stderr.decode("utf-8").replace("\r\n", "\n")

    def same(self, *args, cwd=ROOT):
        self.assertEqual(self.standalone(*args, cwd=cwd), self.python(*args, cwd=cwd), args)

    def test_no_python_is_on_the_path(self):
        self.assertIsNone(shutil.which("python", path=self.env["PATH"]))

    def test_version_and_help(self):
        from veyra import __version__

        code, out, _ = self.standalone("--version")
        self.assertEqual((code, out), (0, f"veyra {__version__} (spec revision 0.5)\n"))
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
        code, _, err = self.standalone("eval", "--python", "examples/frames.vey")
        self.assertEqual(code, 2)
        self.assertIn("no Python", err)

    def test_check_and_eval(self):
        for f in ("examples/frames.vey", "examples/controller_math.vey", "examples/mistakes.vey", "examples/dyson_swarm.vey"):
            with self.subTest(f):
                self.same("check", f)
                self.same("eval", f)
        self.same("eval", "examples/robot_math")
        self.same("eval", "--all", "examples/frames.vey")
        self.same("check", "nowhere.vey")
        self.same("eval", "examples")  # a folder with no veyra.toml

    def test_check_from_the_standard_input(self):
        src = b"module t {\n    export const x = 2 mm + 3 s;\n}\n"
        got = self.standalone("check", "-", "--name", "piped.vey", stdin=src)
        self.assertEqual(got[0], 1)
        self.assertIn("piped.vey", got[2])
        self.assertIn("UNIT_MISMATCH", got[2])

    def test_explain_annotations_targets(self):
        self.same("explain", "UNIT_MISMATCH")
        self.same("targets", "examples/robot_math")
        code, out, _ = self.standalone("annotations")
        self.assertEqual(code, 0)
        self.assertIn("@mechanics", out)

    def test_tests_and_fmt(self):
        self.same("test", "examples/arm_reach_tests.vey")
        self.same("test", "examples/robot_math")
        self.same("fmt", "--check", "examples/frames.vey")
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "messy.vey"
            f.write_text("module m {\n  export const a=1 mm;\n}\n", encoding="utf-8")
            code, out, _ = self.standalone("fmt", str(f))
            self.assertEqual((code, out), (0, f"formatted {f}\n1 of 1 file(s) reformatted\n"))
            self.assertEqual(f.read_text(encoding="utf-8"), "module m {\n    export const a = 1 mm;\n}\n")

    def test_a_program_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "greet.vey"
            f.write_text('module greet {\n    import std.io as io;\n    export fn main(args: Array<Text>) -> Int {\n'
                         '        io.print("hello " + join(args, ","));\n        return 3;\n    }\n}\n', encoding="utf-8")
            code, out, err = self.standalone("run", str(f), "a", "b c")
            self.assertEqual((code, out), (3, "hello a,b c\n"), err)
            code, out, err = self.standalone("run", str(f), "again")  # built once, then kept
            self.assertEqual((code, out), (3, "hello again\n"), err)

    def test_a_system_diagram(self):
        from test_system_diagram import DEVICE, QUAD, with_system

        drawn = with_system(f'sch.system({DEVICE}.pico, name: "quad_system")')
        for text, made in ((drawn, ["quad_system.svg"]), (QUAD, None)):
            with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
                for d in (a, b):
                    (Path(d) / "quad.vey").write_text(text, encoding="utf-8")
                got = self.standalone("diagram", "quad.vey", "--no-open", "--out", "d", cwd=a)
                want = self.python("diagram", "quad.vey", "--no-open", "--out", "d", cwd=b)
                self.assertEqual(got, want)
                for d in (a, b):
                    out = Path(d) / "d"
                    self.assertEqual(sorted(p.name for p in out.iterdir()) if out.exists() else None, made)

    def test_a_new_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, err = self.standalone("init", "arm-kit", cwd=tmp)
            self.assertEqual(code, 0, err)
            pkg = Path(tmp) / "arm-kit"
            self.assertTrue((pkg / "veyra.toml").is_file())
            code, out, err = self.standalone("check", cwd=pkg)
            self.assertEqual(code, 0, err)
            code, out, err = self.standalone("test", cwd=pkg)
            self.assertIn("passed", out)


if __name__ == "__main__":
    unittest.main()
