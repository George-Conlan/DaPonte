"""The checker written in Veyra lists the standard modules written in Veyra (compiler/src/checker.vey,
`veyra_stdlib`); the Python loader finds them by their files in src/veyra/stdlib. The two must name the same
modules, or one checker loads a module the other calls planned."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class StdlibList(unittest.TestCase):
    def test_list_matches_the_folder(self):
        text = (ROOT / "compiler" / "src" / "checker.vey").read_text(encoding="utf-8")
        m = re.search(r"const veyra_stdlib = \[(.*?)\];", text, re.S)
        listed = sorted(re.findall(r'"std\.(\w+)"', m.group(1)))
        files = sorted(p.stem for p in (ROOT / "src" / "veyra" / "stdlib").glob("*.vey"))
        self.assertEqual(listed, files)


if __name__ == "__main__":
    unittest.main()
