"""`daponte explain` and `daponte inspect` (spec 16.1)."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401

from daponte.cli import main

ROOT = Path(__file__).resolve().parents[1]

MANIFEST = '[package]\nname = "bot"\nversion = "0.1.0"\nentry = "src/main.dp"\n'
MAIN = """module main {
    frame base;
    /// How far the cup is.
    export const cup_x = CUP;
    export const link = 200 mm;
    export const shoulder_mass = synthetic(0.1 kg);
    export @mechanics module robot {
        import std.mechanics as mech;
        export const arm = mech.chain(base: base, joints: [
            mech.revolute(name: "shoulder", axis: "y", offset: [0 mm, 0 mm, 50 mm], lower: -90 deg, upper: 90 deg,
                          mass: shoulder_mass),
            mech.revolute(name: "elbow", axis: "y", offset: [0 mm, 0 mm, link], lower: -150 deg, upper: 150 deg)
        ], tool: [0 mm, 0 mm, 150 mm]);
        export const reach_cup = mech.ik(arm, point(cup_x, 0 mm, 100 mm, frame: base));
    }
}
"""


def run(*args) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        rc = main(list(args))
    return rc, out.getvalue()


class Explain(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "src").mkdir()
        (self.root / "daponte.toml").write_text(MANIFEST, encoding="utf-8")
        self.write("250 mm")

    def write(self, cup: str) -> None:
        (self.root / "src/main.dp").write_text(MAIN.replace("CUP", cup), encoding="utf-8")

    def test_codes(self):
        rc, text = run("explain", "CHOICE_STALE")
        self.assertEqual(rc, 0)
        self.assertIn("CHOICE_STALE: Inputs to a resolved `choose` changed", text)
        self.assertEqual(run("explain", "NOT_A_CODE")[0], 1)

    def test_a_value_and_what_it_rests_on(self):
        rc, text = run("explain", "reach_cup", str(self.root))
        self.assertEqual(rc, 0, text)
        self.assertIn("robot.reach_cup: a const at main.dp:14", text)
        self.assertIn("rests on these parameters:", text)
        self.assertIn("cup_x = 250 mm   [authored; line 4]", text)
        self.assertIn("shoulder_mass = 0.1 kg   [synthetic: shoulder_mass; line 6]", text)
        self.assertIn("value: [", text)

    def test_which_parameter_produced_a_failure(self):
        self.write("900 mm")  # beyond the arm's reach
        rc, text = run("explain", "reach_cup", str(self.root))
        self.assertEqual(rc, 1)
        self.assertIn("fails: IK_UNREACHABLE", text)
        self.assertIn("cup_x = 900 mm", text)
        self.assertIn("the parameters above are the inputs to change", text)

    def test_artifacts_and_inspect(self):
        out = self.root / "build"
        run("build", str(self.root), "--out", str(out))
        xml = out / "robot_arm.xml"
        rc, text = run("explain", str(xml))
        self.assertIn("last built because: no earlier build", text)
        self.assertIn("up to date with the current sources", text)
        (self.root / "src/main.dp").write_text(MAIN.replace("CUP", "250 mm").replace("200 mm", "220 mm"),
                                                encoding="utf-8")
        rc, text = run("explain", str(xml))
        self.assertIn("would rebuild now because: link changed", text)
        rc, text = run("inspect", str(xml))
        self.assertEqual(rc, 0, text)
        self.assertIn("type: sim.mjcf", text)
        self.assertIn("robot_arm.xml: matches", text)
        self.assertIn("data: synthetic: shoulder_mass", text)
        xml.write_text(xml.read_text(encoding="utf-8") + "<!-- edit -->", encoding="utf-8")
        rc, text = run("inspect", str(xml))
        self.assertEqual(rc, 1)
        self.assertIn("EDITED since it was built", text)

    def test_unknown_name(self):
        rc, text = run("explain", "nope", str(self.root))
        self.assertEqual(rc, 1)
        self.assertIn("no declaration named 'nope'", text)


if __name__ == "__main__":
    unittest.main()
