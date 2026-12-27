"""A project from when the language was called Veyra (veyra.toml, .vey sources) works as it stands (item 200)."""

import tempfile
import unittest
from pathlib import Path

from daponte.driver import check_file, evaluate

FILES = {"veyra.toml": '[package]\nname = "old"\nversion = "0.1.0"\nentry = "src/main.vey"\n',
         "src/main.vey": "module main {\n    import self.geo as geo;\n    export const r = geo.k * 2;\n}\n",
         "src/geo.vey": "module geo {\n    export const k = 3;\n}\n"}


def written(root: Path, files: dict) -> Path:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    return root


class OldNames(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = written(Path(self.dir.name), FILES)

    def value(self):
        checked = check_file(self.root / "src/main.vey")
        self.assertTrue(checked.ok, [d.message for d in checked.diags])
        return dict((s.name, v) for s, v in evaluate(checked).values)["r"].n

    def test_self_imports_find_vey_files(self):
        self.assertEqual(self.value(), 6)

    def test_a_dp_file_comes_first(self):
        written(self.root, {"src/geo.dp": "module geo {\n    export const k = 5;\n}\n"})
        self.assertEqual(self.value(), 10)


if __name__ == "__main__":
    unittest.main()
