"""Shapes stay where they are put: an outline drawn away from the origin is offset where it was drawn (Open CASCADE
moves a lone circle to twice its place), and an assembly's STEP file places its parts to the last digit."""

import re
import tempfile
import unittest
from pathlib import Path

from daponte import native
from helpers import values

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "eval_std" / "cad_offset_place.dp"
# x and y of each part's box in mm: low corner, then high
WANTED = [(10, -9, 20, 1), (8, -11, 22, 3), (10, -7, 20, -1), (8, -9, 22, 1), (9, -8, 21, 0), (11, 1, 19, 9)]
FAR = """module far {
export @cad module parts {
    import std.cad as cad;
    import std.assembly as asm;
    const b = cad.box([10 mm, 8 mm, 4 mm]);
    export const a = asm.assembly([asm.place(b, id: "one", at: [0 mm, 0 mm, 0 mm]),
        asm.place(b, id: "two", at: [12345.6789 mm, 0 mm, 0 mm])]);
}
}
"""


class InPlace(unittest.TestCase):
    def test_outlines_are_offset_where_they_were_drawn(self):
        boxes = values(FIXTURE.read_text(encoding="utf-8"))["parts.xs"]
        for got, want in zip(boxes, WANTED, strict=True):
            (x0, y0, _), (x1, y1, _) = got
            for g, w in zip((x0, y0, x1, y1), want):
                self.assertAlmostEqual(g.n * 1000, w, places=3)

    def test_an_assembly_places_its_parts_to_the_last_digit(self):
        try:
            native.compiler()
        except (native.NativeUnavailable, native.NotCompiled) as err:
            self.skipTest(str(err))
        from daponte.cli import main
        import contextlib
        import io
        import os
        from unittest import mock

        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "far.dp"
            src.write_text(FAR, encoding="utf-8")
            with mock.patch.dict(os.environ, {"DAPONTE_EVAL": ""}), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["build", str(src), "--out", str(Path(d) / "out")]), 0)
            step = next((Path(d) / "out").rglob("*.step")).read_text(encoding="utf-8")
        xs = [float(x) for x in re.findall(r"CARTESIAN_POINT\('',\(([-0-9.E+]+),", step)]
        self.assertTrue(any(abs(x - 12345.6789) < 1e-9 for x in xs), max(xs))


if __name__ == "__main__":
    unittest.main()
