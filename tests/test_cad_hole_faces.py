"""Holes in parts that stand higher somewhere else (the foot of an angle bracket): drilled, counterbored, countersunk,
tapped and blind from the face the drill meets, and refused when they would gouge the wall beside them. cad.rotate
keeps a part's named features, turned with it. Both evaluators must say the same (roadmap item 199)."""

import contextlib
import io
import math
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

ANGLE = """    const angle = cad.union(cad.box(size: [80 mm, 60 mm, 8 mm]),
                            cad.translate(cad.box(size: [8 mm, 60 mm, 60 mm]), x: -36 mm, y: 0 mm, z: 26 mm));
"""
SOLID = 80 * 60 * 8 + 8 * 60 * 52  # mm^3
TIP = math.tan(math.radians(59))

# (name, the hole's arguments, the volume it takes out in mm^3)
CUTS = [
    ("plain", "diameter: 6 mm, x: 20 mm, y: 20 mm", math.pi * 9 * 8),
    ("bored", "diameter: 5 mm, counterbore: 9 mm, counterbore_depth: 4 mm, x: 20 mm, y: 20 mm",
     math.pi * (2.5 ** 2 * 4 + 4.5 ** 2 * 4)),
    ("sunk", "diameter: 5 mm, countersink: 10 mm, x: 20 mm, y: 20 mm",
     math.pi * (2.5 ** 2 * 5.5 + 2.5 / 3 * (25 + 12.5 + 6.25))),
    ("blind", "diameter: 3 mm, depth: 4 mm, x: 20 mm, y: 20 mm", math.pi * 1.5 ** 2 * (4 + 1.5 / TIP / 3)),
    ("along", "diameter: 3 mm, depth: 4 mm, x: 20 mm, y: 20 mm, z: 4 mm, along: [0, 0, -1]",
     math.pi * 1.5 ** 2 * (4 + 1.5 / TIP / 3)),
]

REFUSED = [
    ("wall", "diameter: 6 mm, x: -30 mm, y: 20 mm", "would cut into the part beside it, above the face it is drilled in (z = 4 mm)"),
    ("edge", "diameter: 6 mm, x: 38 mm, y: 20 mm", "breaks out through the edge of the part or into another hole"),
    ("off", "diameter: 6 mm, x: 60 mm, y: 0 mm", "is not inside the part"),
    ("deep", "diameter: 3 mm, depth: 9 mm, x: 20 mm, y: 20 mm", "is 9 mm deep but the part is only 8 mm thick"),
    ("float", "diameter: 3 mm, x: 20 mm, y: 20 mm, z: 9 mm, along: [0, 0, -1]", "5 mm off the part"),
]

TURNED = """@cad module p {
    import std.cad as cad;
    const plate = cad.pocket(cad.hole(cad.box(size: [80 mm, 60 mm, 8 mm]), diameter: 6 mm +/- 0.1 mm, x: 20 mm, y: 10 mm, name: "h"),
                             sketch: cad.rect(width: 20 mm, height: 8 mm, x: -20 mm), depth: 3 mm, name: "p");
    export const flat = cad.rotate(plate, axis: "z", angle: 90 deg, about: [10 mm, 0 mm, 0 mm]);
    export const fx = flat.features.h.x;
    export const fy = flat.features.h.y;
    export const pw = flat.features.p.width;
    export const pl = flat.features.p.length;
    export const up = cad.rotate(plate, axis: "x", angle: 90 deg);
    export const ux = up.features.h.x;
    export const uy = up.features.h.y;
    export const ud = up.features.h.diameter;
}
"""


def run(argv, env: str) -> tuple:
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, {"DAPONTE_EVAL": env}), contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        try:
            code = cli_main(argv)
        except SystemExit as e:
            code = e.code
    return code, out.getvalue() + err.getvalue()


@needs_cad
class HoleFaces(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def said(self, name: str, text: str, env: str) -> tuple:
        path = Path(self.tmp.name) / f"{name}.dp"
        path.write_text(text, encoding="utf-8")
        return run(["eval", str(path)], env)

    def check(self, env: str) -> None:
        cuts = "".join(f'    export const {n} = cad.volume(cad.hole(angle, {how}, name: "{n}_h"));\n' for n, how, _ in CUTS)
        status, said = self.said("cuts", "@cad module p {\n    import std.cad as cad;\n" + ANGLE + cuts + "}\n", env)
        self.assertEqual(status, 0, said)
        got = dict(re.findall(r"^(\w+)\s+=\s+([\d.]+) cm\^3", said, re.M))
        for name, _, out in CUTS:
            with self.subTest(name):
                self.assertAlmostEqual(float(got[name]) * 1000, SOLID - out, delta=6, msg=said)
        for name, how, message in REFUSED:
            with self.subTest(name):
                status, said = self.said(name, "@cad module p {\n    import std.cad as cad;\n" + ANGLE
                                         + f'    export const part = cad.hole(angle, {how}, name: "{name}_h");\n}}\n', env)
                self.assertNotEqual(status, 0, said)
                self.assertIn("error[FEATURE_INVALID]", said)
                self.assertIn(message, said)
        status, said = self.said("turned", TURNED, env)
        self.assertEqual(status, 0, said)
        got = {k: v.strip() for k, v in re.findall(r"^(\w+)\s+=\s+(.*)$", said, re.M)}
        self.assertEqual({k: got[k] for k in ("fx", "fy", "pw", "pl", "ux", "uy")},
                         {"fx": "0 mm", "fy": "10 mm", "pw": "8 mm", "pl": "20 mm", "ux": "20 mm", "uy": "0 mm"}, said)
        self.assertIn("0.1", got["ud"])
        self.assertIn("features: h, p", got["up"])

    def test_python(self):
        self.check("python")

    def test_in_daponte(self):
        if shutil.which("g++") is None or native.cad_worker() is None:
            self.skipTest("needs the evaluator in Da Ponte with Gmsh and Open CASCADE set up")
        self.check("")


if __name__ == "__main__":
    unittest.main()
