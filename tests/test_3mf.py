"""3MF export (roadmap item 41): printable parts with Da Ponte metadata, reproducible byte for byte.
Skipped without CadQuery."""

import contextlib
import io
import tempfile
import unittest
import zipfile
from pathlib import Path

import helpers  # noqa: F401

from daponte import std_cad
from daponte.cli import main

SRC = """module m {
    export @cad module parts {
        import std.cad as cad;
        import std.material as mat;
        export const bracket = mat.assign(cad.hole(cad.extrude(cad.rect(60 mm, 20 mm), 6 mm),
                                                   x: 0 mm, y: 0 mm, diameter: 5 mm, name: "mount"),
                                          mat.named("petg"));
    }
}
"""


def build(tmp: Path, *args) -> tuple[int, str]:
    f = tmp / "m.dp"
    f.write_text(SRC, encoding="utf-8")
    err = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
        code = main(["build", str(f), "--out", str(tmp / "out"), "--clean", *args])
    return code, err.getvalue()


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class ThreeMF(unittest.TestCase):
    def test_3mf_has_daponte_metadata_and_no_timestamp(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            self.assertEqual(build(tmp, "--format", "3mf")[0], 0)
            path = tmp / "out" / "parts_bracket.3mf"
            with zipfile.ZipFile(path) as z:
                model = z.read("3D/3dmodel.model").decode("utf-8")
                self.assertTrue(all(i.date_time == (1980, 1, 1, 0, 0, 0) for i in z.infolist()))
            self.assertIn('unit="millimeter"', model)
            self.assertIn('<metadata name="Title">parts.bracket</metadata>', model)
            self.assertIn("<metadata name=\"Application\">Da Ponte ", model)
            self.assertIn("material PETG (bulk); features mount", model)
            self.assertNotIn("CreationDate", model)
            self.assertFalse((tmp / "out" / "parts_bracket.stl").exists())  # only what was asked for

    def test_3mf_is_reproducible(self):
        outs = []
        for _ in range(2):
            with tempfile.TemporaryDirectory() as tmp:
                tmp = Path(tmp)
                self.assertEqual(build(tmp, "--format", "3mf")[0], 0)
                outs.append((tmp / "out" / "parts_bracket.3mf").read_bytes())
        self.assertEqual(outs[0], outs[1])

    def test_unknown_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, err = build(Path(tmp), "--format", "obj")
            self.assertEqual(code, 2)
            self.assertIn("unknown format obj; choose from stl, step, 3mf", err)


if __name__ == "__main__":
    unittest.main()
