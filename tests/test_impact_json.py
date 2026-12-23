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
