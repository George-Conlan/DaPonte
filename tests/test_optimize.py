"""@optimize and new choose methods (roadmap item 56; spec 9.5, 9.11): seeded random search and golden-section
refinement, each recorded with its settings and every evaluated candidate, with no global-optimum claim."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from helpers import check_text

from daponte.cli import main

SRC = """@optimize module design {
    export const length: Length = choose in 100 mm .. 300 mm
        minimizing (length - 220 mm) * (length - 220 mm)
        subject to [CONSTRAINT]
        with (method: METHOD);
}
"""


def resolve(method: str, constraint: str = "length >= 100 mm") -> tuple[int, str, dict]:
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "design.dp"
        f.write_text(SRC.replace("METHOD", method).replace("CONSTRAINT", constraint), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = main(["resolve", str(f)])
        choices = Path(tmp) / "daponte.choices"
        data = json.loads(choices.read_text(encoding="utf-8")) if choices.exists() else {}
        return code, out.getvalue(), data


class Methods(unittest.TestCase):
    def test_golden_section_finds_the_minimum(self):
        code, text, data = resolve("golden(tolerance: 0.5 mm)")
        self.assertEqual(code, 0, text)
        entry = data["choices"]["length"]
        self.assertAlmostEqual(entry["value"]["si"], 0.220, delta=0.0005)
        self.assertEqual(entry["settings"]["method"], "golden")
        self.assertIn("unimodal", entry["settings"]["note"])
        self.assertLess(len(entry["candidates"]), 30)  # far fewer evaluations than a 0.5 mm grid (401)
        self.assertIn("a local optimum to within the tolerance", text)

    def test_golden_respects_constraints(self):
        code, text, data = resolve("golden(tolerance: 0.5 mm)", "length <= 200 mm")
        self.assertEqual(code, 0, text)
        entry = data["choices"]["length"]
        self.assertLessEqual(entry["value"]["si"], 0.200 + 1e-12)
        self.assertGreater(entry["value"]["si"], 0.198)

    def test_random_search_is_seeded_and_recorded(self):
        code, text, data = resolve("random(samples: 40, seed: 7)")
        self.assertEqual(code, 0, text)
        entry = data["choices"]["length"]
        self.assertEqual(entry["seed"], 7)
        self.assertEqual(len(entry["candidates"]), 42)  # both ends plus 40 samples
        again = resolve("random(samples: 40, seed: 7)")[2]
        again_entry = again["choices"]["length"]
        self.assertEqual(entry["value"], again_entry["value"])
        self.assertIn("sampling does not establish an optimum", text)

    def test_method_settings_are_checked(self):
        bad = SRC.replace("CONSTRAINT", "length >= 100 mm")
        self.assertEqual(check_text(bad.replace("METHOD", "random(samples: 0, seed: 1)")).diags.codes(),
                         ["CHOICE_METHOD_INVALID"])
        self.assertEqual(check_text(bad.replace("METHOD", "golden(tolerance: 1 s)")).diags.codes(),
                         ["TYPE_UNIT_MISMATCH"])
        self.assertEqual(check_text(bad.replace("METHOD", "anneal(steps: 5)")).diags.codes(),
                         ["CHOICE_METHOD_INVALID"])

    def test_optimize_is_supported(self):
        r = check_text(SRC.replace("METHOD", "grid(step: 10 mm)").replace("CONSTRAINT", "length >= 100 mm"))
        self.assertNotIn("ANNOTATION_NOT_YET_SUPPORTED", r.diags.codes())


if __name__ == "__main__":
    unittest.main()
