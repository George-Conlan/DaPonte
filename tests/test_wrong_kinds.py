"""Values whose units fit but which measure something else: a torque given for an energy, a frequency for a rate of
turning, a difference of temperatures for a temperature. Every line of tests/fixtures/wrong_kinds.dp marked "wrong" is
an error, and no other line is."""

import re
import unittest
from pathlib import Path

from helpers import check_text

SOURCE = (Path(__file__).resolve().parent / "fixtures" / "wrong_kinds.dp").read_text(encoding="utf-8")


class WrongKinds(unittest.TestCase):
    def test_every_marked_line_and_no_other(self):
        marked = [n for n, line in enumerate(SOURCE.split("\n"), 1) if line.endswith("// wrong")]
        found = sorted({SOURCE.count("\n", 0, d.span.start) + 1 for d in check_text(SOURCE).diags})
        self.assertEqual(found, marked)
        self.assertEqual(len(marked), len(re.findall("// wrong", SOURCE)))


if __name__ == "__main__":
    unittest.main()
