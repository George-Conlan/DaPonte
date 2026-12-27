"""`daponte impact --format json` (spec 16.6): the machine-readable report, with affected parts, robots and jobs."""

import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import helpers  # noqa: F401

from daponte import std_cad, std_sim
from daponte.cli import main

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "examples" / "forearm" / "src"
ARM = SRC / "arm.dp"


def run(*args, entry=ARM) -> tuple[int, str]:
    out = io.StringIO()
    with redirect_stdout(out):
        code = main(["impact", str(entry), *args])
    return code, out.getvalue()


RECORDS = """module m {
    record Inner { area: Area; label: Text; }
    record Sail { lightness: Scalar; hovers: Bool; inner: Inner; fixed: Length; }
    export const density = 0.7;
    export const sail = Sail(lightness: 0.77 / density, hovers: density < 0.77,
                             inner: Inner(area: density * 10 [m^2], label: "same"), fixed: 2 mm);
}
"""


# `broken` fails when evaluated (an index past the end); nothing about `a` needs it.
UNRELATED_FAILURE = """module m {
    export const a = 10 mm;
    export const b = a * 2;
    export const broken = [1, 2][5];
}
"""


class RecordFields(unittest.TestCase):
    """A changed record is shown field by field, so a change inside it is not hidden behind its type's name."""

    def setUp(self):
        import tempfile

        self.tmp = tempfile.TemporaryDirectory()
        self.file = Path(self.tmp.name) / "sail.dp"
        self.file.write_text(RECORDS, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_text_names_each_changed_field(self):
        code, text = run("density", "--to", "0.8", "--python", entry=self.file)
        self.assertEqual(code, 0, text)
        self.assertIn("  sail                         Sail: 3 fields changed\n", text)
        self.assertIn("    sail.lightness             1.1 → 0.9625\n", text)
        self.assertIn("    sail.hovers                true → false\n", text)
        self.assertIn("    sail.inner.area            7 m^2 → 8 m^2\n", text)
        self.assertNotIn("sail.fixed", text)
        self.assertNotIn("sail.inner.label", text)

    def test_without_a_new_value_only_what_is_shown_is_worked_out(self):
        self.file.write_text(UNRELATED_FAILURE, encoding="utf-8")
        code, text = run("a", "--python", entry=self.file)
        self.assertEqual(code, 0, text)
        self.assertTrue(text.startswith("a: 10 mm   ("), text)
        self.assertIn("  b                            const", text)
        code, text = run("a", "--format", "json", "--python", entry=self.file)
        self.assertEqual(code, 0, text)
        self.assertEqual(json.loads(text)["affected"][0]["before"], "20 mm")

    def test_json_lists_the_fields(self):
        code, text = run("density", "--to", "0.8", "--format", "json", "--python", entry=self.file)
        self.assertEqual(code, 0, text)
        sail = next(e for e in json.loads(text)["affected"] if e["name"] == "sail")
        self.assertEqual(sail["fields"], [{"name": "lightness", "before": "1.1", "after": "0.9625"},
                                          {"name": "hovers", "before": "true", "after": "false"},
                                          {"name": "inner.area", "before": "7 m^2", "after": "8 m^2"}])


@unittest.skipUnless(std_cad.available() and std_sim.available(), "the forearm example needs CadQuery and MuJoCo")
class ImpactJson(unittest.TestCase):
    def test_longer_forearm(self):
        code, text = run("forearm.length", "--to", "220 mm ± 0.15 mm", "--format", "json")
        self.assertEqual(code, 0)
        r = json.loads(text)
        self.assertEqual(r["schema"], "daponte.impact/1")
        self.assertEqual((r["target"]["before"], r["target"]["after"]), ("180 mm ± 0.15 mm", "220 mm ± 0.15 mm"))
        self.assertEqual(r["target"]["location"]["line"], 10)
        self.assertTrue(r["artifacts"]["parts"])
        self.assertTrue(r["artifacts"]["robots"])
        self.assertEqual(r["artifacts"]["jobs"], [])  # arm.dp does not import the machining plan
        statuses = {e["status"] for e in r["affected"]}
        self.assertIn("changed", statuses)
        for e in r["affected"]:
            self.assertIn(e["artifact"], (None, "part", "robot", "job"))
        reach = next(e for e in r["affected"] if e["name"] == "robot.reach")
        self.assertEqual(reach["status"], "changed")
        self.assertNotEqual(reach["before"], reach["after"])

    def test_jobs_are_reported(self):
        code, text = run("forearm.length", "--to", "220 mm ± 0.15 mm", "--format", "json", entry=SRC / "machining.dp")
        self.assertEqual(code, 0)
        r = json.loads(text)
        self.assertIn("milling.forearm_job", r["artifacts"]["jobs"])
        job = next(e for e in r["affected"] if e["name"] == "milling.forearm_job")
        self.assertEqual((job["artifact"], job["status"]), ("job", "changed"))
        self.assertEqual(job["via"][0], "forearm.length")
        self.assertEqual(job["via"][-1], "milling.forearm_job")

    def test_without_a_new_value(self):
        code, text = run("forearm.length", "--format", "json")
        self.assertEqual(code, 0)
        r = json.loads(text)
        self.assertNotIn("status", r["target"])
        self.assertTrue(r["affected"])

    def test_text_is_still_the_default(self):
        code, text = run("forearm.length")
        self.assertEqual(code, 0)
        self.assertTrue(text.startswith("forearm.length: 180 mm"))


if __name__ == "__main__":
    unittest.main()
