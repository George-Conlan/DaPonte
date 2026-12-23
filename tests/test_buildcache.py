"""Incremental builds (spec 7.6, 16.2; B12): content-hashed cache keys, and incremental == clean."""

import contextlib
import io
import json
import shutil
import tempfile
import textwrap
import unittest
from pathlib import Path

import helpers  # noqa: F401
from helpers import needs_cad

from daponte import std_cad
from daponte.cli import main

ROOT = Path(__file__).resolve().parents[1]

MANIFEST = """
[package]
name = "bot"
version = "0.1.0"
edition = "robotics-1"
entry = "src/main.dp"

[targets.fw]
kind = "firmware"
export = "control"
"""

MAIN = """
module main {
    frame base;
    export const link_mass = MASS;
    export const reach = choose in [100 mm, 200 mm];
    export const label = "unrelated";
    export @mechanics module robot {
        import std.mechanics as mech;
        export const arm = mech.chain(base: base, joints: [
            mech.revolute(name: "shoulder", axis: "y", offset: [0 mm, 0 mm, 50 mm], lower: -90 deg, upper: 90 deg,
                          mass: link_mass)
        ], tool: [0 mm, 0 mm, reach]);
    }
    export module control {
        export fn twice(x: Length) -> Length = x * 2;
        export const gain = GAIN;
    }
}
"""


class Project:
    def __init__(self, mass="0.1 kg", gain="2"):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "src").mkdir()
        (self.root / "daponte.toml").write_text(textwrap.dedent(MANIFEST), encoding="utf-8")
        self.write(mass, gain)
        self.run("resolve", str(self.root / "src/main.dp"))

    def write(self, mass="0.1 kg", gain="2", label='"unrelated"'):
        text = MAIN.replace("MASS", mass).replace("GAIN", gain).replace('"unrelated"', label)
        (self.root / "src/main.dp").write_text(text, encoding="utf-8")

    def run(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = main(list(args))
        return rc, out.getvalue()

    def build(self, *flags: str, out: Path | None = None) -> tuple[int, str]:
        return self.run("build", str(self.root), "--out", str(out or self.root / "build"), *flags)

    def close(self):
        self.tmp.cleanup()


def files(folder: Path) -> dict[str, bytes]:
    """Artifact bytes; metadata (with its provenance timestamp) and the cache are compared separately."""
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*"))
            if p.is_file() and p.name != ".daponte-cache.json" and not p.name.endswith(".meta.json")}


def metas(folder: Path) -> dict[str, dict]:
    out = {}
    for p in sorted(folder.rglob("*.meta.json")):
        m = json.loads(p.read_text(encoding="utf-8"))
        m.pop("created")  # a provenance field: the only thing allowed to differ
        out[p.relative_to(folder).as_posix()] = m
    return out


class AFailureDoesNotStopTheBuild(unittest.TestCase):
    @needs_cad
    def test_the_rest_are_built(self):
        # one artifact's writer fails (as the V8's intake plenum once crashed the PDF writer, item 177h): it is
        # reported, the others are still written, and the build exits 1 naming the one that failed
        from unittest import mock

        from daponte import cli

        p = Project()
        self.addCleanup(p.close)
        real = cli._write_artifact

        def writer(kind, sym, value, out, formats, ev=None):
            if sym.qualified.endswith("robot.arm"):
                raise ValueError("'vertices' must be 2D")
            return real(kind, sym, value, out, formats, ev)

        src = MAIN.replace("MASS", "0.1 kg").replace("GAIN", "2").replace(
            "    export module control {",
            "    export @cad module parts {\n        import std.cad as cad;\n"
            "        export const plate = cad.box([20 mm, 10 mm, 3 mm]);\n    }\n    export module control {")
        (p.root / "src/main.dp").write_text(src, encoding="utf-8")
        with mock.patch.object(cli, "_write_artifact", writer):
            rc, text = p.build()
        self.assertEqual(rc, 1, text)
        self.assertIn("robot.arm: internal error while writing it (ValueError: 'vertices' must be 2D)", text)
        self.assertIn("1 of 2 artifacts failed: robot.arm; the others were built", text)
        self.assertTrue((p.root / "build" / "parts_plate.stl").exists(), text)
        rc, text = p.build()  # the part built is up to date; the one that failed is tried again
        self.assertIn("parts.plate: up to date", text)
        self.assertIn("rebuilt because: no earlier build", text)


class Incremental(unittest.TestCase):
    def setUp(self):
        self.p = Project()
        self.addCleanup(self.p.close)

    def test_second_build_is_up_to_date(self):
        rc, text = self.p.build()
        self.assertEqual(rc, 0, text)
        self.assertIn("rebuilt because: no earlier build", text)
        rc, text = self.p.build()
        self.assertIn("robot.arm: up to date", text)
        self.assertIn("everything is up to date", text)

    def test_only_what_depends_on_a_change_is_rebuilt(self):
        self.p.build()
        self.p.write(label='"something else"')  # nothing the robot depends on
        rc, text = self.p.build()
        self.assertIn("robot.arm: up to date", text)
        self.p.write(mass="0.2 kg")
        rc, text = self.p.build()
        self.assertIn("rebuilt because: link_mass changed", text)

    def test_a_recorded_choice_is_an_input(self):
        self.p.build()
        choices = self.p.root / "daponte.choices"
        data = json.loads(choices.read_text(encoding="utf-8"))
        data["choices"]["reach"]["value"] = {"index": 1, "display": "200 mm"}  # as if re-resolved
        choices.write_text(json.dumps(data), encoding="utf-8")
        rc, text = self.p.build()
        self.assertIn("rebuilt because: reach changed", text)

    def test_firmware_target_and_clean_flag(self):
        rc, text = self.p.run("build", str(self.p.root), "--target", "fw")
        self.assertIn("rebuilt because: no earlier build", text)
        rc, text = self.p.run("build", str(self.p.root), "--target", "fw")
        self.assertIn("fw: up to date", text)
        self.p.write(gain="3")
        rc, text = self.p.run("build", str(self.p.root), "--target", "fw")
        self.assertIn("rebuilt because: control.gain changed", text)
        rc, text = self.p.run("build", str(self.p.root), "--target", "fw", "--clean")
        self.assertIn("rebuilt because: no earlier build", text)

    def test_cache_key_has_no_timestamps(self):
        self.p.build()
        cache = json.loads((self.p.root / "build/.daponte-cache.json").read_text(encoding="utf-8"))
        text = json.dumps(cache)
        for word in ("time", "date", "mtime"):
            self.assertNotIn(word, text)

    def test_B12_incremental_rebuild_equals_clean_rebuild(self):
        incremental = self.p.root / "build"
        self.p.build(out=incremental)
        self.p.write(mass="0.3 kg", gain="5")
        self.p.build(out=incremental)  # incremental: robot rebuilt from the cache state
        self.p.run("build", str(self.p.root), "--target", "fw", "--out", str(incremental / "fw"))
        clean = self.p.root / "clean"
        self.p.build("--clean", out=clean)
        self.p.run("build", str(self.p.root), "--target", "fw", "--out", str(clean / "fw"), "--clean")
        self.assertEqual(files(incremental), files(clean))
        self.assertTrue(files(clean))  # something was actually compared
        self.assertEqual(metas(incremental), metas(clean))

    def test_metadata_describes_each_artifact(self):
        self.p.write(mass="0.1 kg")
        self.p.build("--release")  # link_mass is a plain authored value here, so the release policy passes
        m = json.loads((self.p.root / "build/robot_arm.meta.json").read_text(encoding="utf-8"))
        for field in ("artifact_id", "artifact_type", "schema_version", "producer", "source", "inputs",
                      "numeric_profile", "conventions", "settings", "status", "diagnostics", "content", "created",
                      "reproducibility", "provenance"):
            self.assertIn(field, m)
        self.assertEqual(m["artifact_type"], "sim.mjcf")
        self.assertEqual(m["source"], {"declaration": "robot.arm", "file": "src/main.dp", "line": 9})
        self.assertIn("link_mass", m["inputs"]["declarations"])
        self.assertEqual(m["reproducibility"]["class"], "content")
        self.assertEqual(m["provenance"]["policy"]["name"], "release")
        self.assertTrue(m["artifact_id"].startswith("bot:robot.arm@"))
        digest = m["content"]["robot_arm.xml"]
        import hashlib
        self.assertEqual(digest, hashlib.sha256((self.p.root / "build/robot_arm.xml").read_bytes()).hexdigest())

    def test_deleting_metadata_triggers_a_rebuild(self):
        self.p.build()
        (self.p.root / "build/robot_arm.meta.json").unlink()
        rc, text = self.p.build()
        self.assertIn("output files were missing or edited", text)


class Limits(unittest.TestCase):
    def project(self, limits: str, body: str) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "src").mkdir()
        (root / "daponte.toml").write_text(textwrap.dedent(MANIFEST).split("[targets")[0] + limits, encoding="utf-8")
        (root / "src/main.dp").write_text("module main {\n" + body + "\n}\n", encoding="utf-8")
        return root

    def run_eval(self, root: Path) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            main(["eval", str(root / "src/main.dp")])
        return out.getvalue()

    LOOP = "fn count(n: Int) -> Int {\n var c = 0;\n for i in 0..n { c = c + 1; }\n return c;\n}\nexport const x = count(500);"

    def test_loop_budget_from_the_manifest(self):
        text = self.run_eval(self.project("[limits]\nloop_steps = 100\n", self.LOOP))
        self.assertIn("EVAL_BUDGET_EXCEEDED", text)
        self.assertIn("loops ran more than 100 iterations", text)
        self.assertIn("incomplete, not wrong", text)
        self.assertIn("x = 500", self.run_eval(self.project("", self.LOOP)))

    def test_call_depth_budget(self):
        body = "fn down(n: Int) -> Int = if n <= 0 { 0 } else { down(n - 1) };\nexport const x = down(50);"
        self.assertIn("call depth exceeded 10", self.run_eval(self.project("[limits]\ncall_depth = 10\n", body)))
        self.assertIn("x = 0", self.run_eval(self.project("", body)))

    def test_bad_limits(self):
        from daponte.driver import check_file
        for limits in ("[limits]\nloop_steps = 0\n", "[limits]\nspeed = 3\n", '[limits]\ncall_depth = "deep"\n'):
            root = self.project(limits, "export const a = 1;")
            self.assertIn("MANIFEST_INVALID", check_file(root / "src/main.dp").diags.codes(), limits)


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class CadDeterminism(unittest.TestCase):
    def test_part_and_gcode_bytes_are_reproducible(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            for out in (a, b):
                with contextlib.redirect_stdout(io.StringIO()):
                    main(["build", str(ROOT / "examples/forearm"), "--target", "milling", "--out", out, "--clean"])
                    main(["build", str(ROOT / "examples/forearm"), "--target", "forearm", "--out", out, "--clean"])
            self.assertEqual(files(Path(a)), files(Path(b)))


if __name__ == "__main__":
    unittest.main()
