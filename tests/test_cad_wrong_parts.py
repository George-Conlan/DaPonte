"""Parts that came out other than asked, with no error: a steep draft that stopped short, a shell too thick to leave a
hollow, and a draft of 90 deg that laid the sides flat. Also clearer messages for an arc through three points in a
line, and cad.mass taking the density of the part's own material. Each case runs in the Python evaluator and, where it
is built here, the evaluator written in Da Ponte, and both must say the same."""

import contextlib
import io
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import needs_cad

from daponte import native
from daponte.cli import main as cli_main


def part(body: str) -> str:
    return "@cad module p {\n    import std.cad as cad;\n    import std.material as mat;\n" + body + "\n}\n"


# (name, body, code or None, the message, the help)
CASES = [
    ("steep_draft", "    export const tall = cad.extrude(cad.rect(2 m, 2 m), height: 0.6 m, draft: 70 deg);",
     "CAD_INVALID", "a 70 deg draft closes this outline up 364 mm from the sketch, before the 600 mm height",
     "make the extrude less than 364 mm tall, use less than 59 deg of draft, or add closes: true to let the sides meet"),
    ("steep_draft_circle", "    export const cone = cad.extrude(cad.circle(10 mm), height: 30 mm, draft: 30 deg);",
     "CAD_INVALID", "a 30 deg draft closes this outline up 17.3 mm from the sketch, before the 30 mm height",
     "make the extrude less than 17.3 mm tall, use less than 18.4 deg of draft, or add closes: true to let the sides meet"),
    ("flat_draft", "    export const flat = cad.extrude(cad.rect(20 mm, 20 mm), height: 5 mm, draft: 90 deg);",
     "CAD_INVALID", "a draft must be less than 90 deg either way, found 90 deg",
     "draft tilts each side away from square to the sketch: at 90 deg the sides would lie flat"),
    ("thick_shell", "    export const thick = cad.shell(cad.box(size: [1 m, 1 m, 0.5 m]), thickness: 600 mm, open: \"+z\");",
     "CAD_INVALID", "a 600 mm wall leaves no hollow in this part",
     "the wall must be thinner than half the part's thinnest section"),
    ("straight_arc", "    export const s = cad.extrude(cad.outline([0 mm, 0 mm], [cad.arc(through: [5 mm, 0 mm], to: [10 mm, 0 mm]), "
     "cad.line([0 mm, 10 mm])]), height: 5 mm);",
     "CAD_INVALID", "an outline's arc 1 from (0, 0) through (5, 0) to (10, 0) mm is a straight line, so no circle "
     "passes through its points", "move through: off the line from the arc's start to to:, or use cad.line"),
    ("mass_no_material", "    export const no_mat = cad.mass(cad.box(size: [10 mm, 10 mm, 10 mm]));",
     "MATERIAL_MISSING", "this part has no material, so cad.mass needs a density",
     "give one: cad.mass(part, density: 2700 [kg/m^3]), or assign a material first with mat.assign"),
    ("holes_filtered", "    const plate = cad.box(size: [100 mm, 80 mm, 5 mm]);\n"
     "    export const drilled = cad.holes(plate, at: [[i * 10 mm, 0 mm] for i in 0..4 if i != 2], diameter: 3 mm, name: \"m\");",
     "TYPE_MISMATCH", "holes: how many points 'at' holds must be known before anything runs, so the holes can be named",
     "write the list out, or build it with a comprehension over fixed ranges: at: [[i * 20 mm, j * 15 mm] for i in 0..5 for j in 0..4]"),
    ("fine", "    const al = mat.material(name: \"aluminium\", density: 2700 [kg/m^3]);\n"
     "    export const assigned = cad.mass(mat.assign(cad.box(size: [10 mm, 10 mm, 10 mm]), al));\n"
     "    export const given = cad.mass(cad.box(size: [10 mm, 10 mm, 10 mm]), density: 1000 [kg/m^3]);\n"
     "    export const peak = cad.bounds(cad.extrude(cad.rect(2 m, 2 m), height: 0.6 m, draft: 70 deg, closes: true));\n"
     "    export const low = cad.bounds(cad.extrude(cad.rect(2 m, 2 m), height: 0.3 m, draft: 70 deg));\n"
     "    export const hollow = cad.volume(cad.shell(cad.box(size: [1 m, 1 m, 0.5 m]), thickness: 100 mm, open: \"+z\"));\n"
     "    export const grid = cad.holes(cad.box(size: [100 mm, 80 mm, 5 mm]), at: [[i * 20 mm - 40 mm, j * 15 mm - 22.5 mm] "
     "for i in 0..5 for j in 0..4] + [[0 mm, 35 mm]], diameter: 3 mm, name: \"m\");\n"
     "    export const grid_vol = cad.volume(grid);\n"
     "    export const out = cad.volume(cad.extrude(cad.rect(20 mm, 20 mm), height: 10 mm, draft: -10 deg));",
     None, "", ""),
]

FINE = {"assigned": "0.0027 kg", "given": "0.001 kg", "low": "[[-1 m, -1 m, 0 m], [1 m, 1 m, 0.3 m]]",
        "hollow": "244000 cm^3", "peak": "[[-1 m, -1 m, 0 m], [1 m, 1 m, 0.36397 m]]"}


def run(argv, env: str) -> tuple:
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, {"DAPONTE_EVAL": env}), contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        try:
            code = cli_main(argv)
        except SystemExit as e:
            code = e.code
    return code, out.getvalue() + err.getvalue()


def native_ready() -> bool:
    return shutil.which("g++") is not None and native.cad_worker() is not None


@needs_cad
class WrongParts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        for name, body, *_ in CASES:
            (cls.dir / f"{name}.dp").write_text(part(body), encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def said(self, name: str, env: str) -> tuple:
        return run(["eval", str(self.dir / f"{name}.dp")], env)

    def check(self, env: str) -> None:
        for name, _, code, message, help_ in CASES:
            with self.subTest(name):
                status, said = self.said(name, env)
                if code is None:
                    self.assertEqual(status, 0, said)
                    values = dict(re.findall(r"^(\w+)\s+=\s+(.*)$", said, re.M))
                    for k, v in FINE.items():
                        self.assertEqual(values.get(k), v, said)
                    self.assertIn("m_21", values.get("grid", ""))
                    self.assertNotIn("m_22", values.get("grid", ""))
                    continue
                self.assertNotEqual(status, 0, said)
                self.assertIn(f"error[{code}]: {message}", said)
                self.assertIn(f"help: {help_}", said)

    def test_python(self):
        self.check("python")

    def test_in_daponte(self):
        if not native_ready():
            self.skipTest("needs the evaluator in Da Ponte with Gmsh and Open CASCADE set up")
        self.check("")


if __name__ == "__main__":
    unittest.main()
