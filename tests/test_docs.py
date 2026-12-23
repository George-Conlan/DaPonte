"""`daponte docs` (spec 17.4): API docs from signatures and /// comments."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401

import daponte

from daponte.cli import main

MANIFEST = """[package]
name = "kit"
version = "1.2.0"
kind = "library"
entry = "src/lib.dp"
license = "UNLICENSED"

[targets.fw]
kind = "firmware"
export = "control"
"""

LIB = """/// Arm helper library.
module lib {
    import self.extra as extra;
    /// The forearm length, measured on the bench.
    export const forearm = measured(180 mm, source: "calipers 2026-11-20");
    /// Joint limits.
    export record Limits {
        /// Lowest allowed angle.
        lower: Angle;
        upper: Angle;
    }
    export enum Mode {
        /// Holding still.
        hold,
        track
    }
    /// Device-safe control math.
    export module control {
        /// Double a length.
        export fn double(x: Length) -> Length = x * 2;
        /// Label for a length: host only.
        export fn label(x: Length) -> Text = "len " + text(x);
    }
    const private_value = 1;
}
"""

EXTRA = """module extra {
    /// Not imported by anything but still documented.
    export const g = 9.81 [m/s^2];
}
"""


class Docs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "src").mkdir()
        (self.root / "daponte.toml").write_text(MANIFEST, encoding="utf-8")
        (self.root / "src/lib.dp").write_text(LIB, encoding="utf-8")
        (self.root / "src/extra.dp").write_text(EXTRA, encoding="utf-8")
        (self.root / "src/unused.dp").write_text("module unused {\n    export const k = 3;\n}\n", encoding="utf-8")

    def build(self, *flags) -> Path:
        out = self.root / "docs"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["docs", str(self.root), "--out", str(out), *flags]), 0)
        return out

    def test_pages_for_every_source_file(self):
        out = self.build()
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["extra.md", "index.md", "lib.md", "unused.md"])

    def test_entries(self):
        lib = (self.build() / "lib.md").read_text(encoding="utf-8")
        self.assertIn("Arm helper library.", lib)
        self.assertIn("The forearm length, measured on the bench.", lib)
        self.assertIn("- Type: Length (L; shown in m)", lib)
        self.assertIn("- Data: measured: calipers 2026-11-20", lib)
        self.assertIn("fn double(x: Length) -> Length", lib)
        self.assertIn("| `x` | Length (L; shown in m) |", lib)
        self.assertIn("- Stage: compiles to C++ for devices", lib)
        self.assertIn("- Stage: host only: joining text runs on the host", lib)
        self.assertIn("| `lower` | Angle (dimensionless; shown in deg) | Lowest allowed angle. |", lib)
        self.assertIn("- `hold`: Holding still.", lib)
        self.assertIn("## Module `control`", lib)
        self.assertNotIn("private_value", lib)  # only exports are documented

    def test_index(self):
        index = (self.build() / "index.md").read_text(encoding="utf-8")
        self.assertIn("# kit 1.2.0", index)
        self.assertIn("A Da Ponte library (edition robotics-1).", index)
        self.assertIn("| `fw` | firmware | `control` |", index)
        self.assertIn("- [lib](lib.md)", index)
        self.assertIn(f"Da Ponte {daponte.__version__}", index)

    def test_html(self):
        out = self.build("--format", "html")
        page = (out / "lib.html").read_text(encoding="utf-8")
        self.assertTrue(page.startswith("<!doctype html>"))
        self.assertIn("<h3><code>forearm</code></h3>", page)
        self.assertIn("-&gt; Length", page)  # escaped
        self.assertIn('<a href="lib.html">lib</a>', (out / "index.html").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
