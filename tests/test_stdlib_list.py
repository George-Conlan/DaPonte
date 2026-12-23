"""The checker written in Da Ponte lists the standard modules written in Da Ponte (compiler/src/checker.dp,
`daponte_stdlib`); the Python loader finds them by their files in src/daponte/stdlib. The two must name the same
modules, or one checker loads a module the other calls planned."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class StdlibList(unittest.TestCase):
    def test_list_matches_the_folder(self):
        text = (ROOT / "compiler" / "src" / "checker.dp").read_text(encoding="utf-8")
        m = re.search(r"const daponte_stdlib = \[(.*?)\];", text, re.S)
        listed = sorted(re.findall(r'"std\.(\w+)"', m.group(1)))
        files = sorted(p.stem for p in (ROOT / "src" / "daponte" / "stdlib").glob("*.dp"))
        self.assertEqual(listed, files)


if __name__ == "__main__":
    unittest.main()
