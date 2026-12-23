"""Structural optimization (roadmap item 90): `choose` with finite-element analysis in the loop, and
concept-level SIMP topology optimization checked against beam theory."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, values, wrap, needs_cad

from daponte import std_fea
from daponte.cli import main

OK, WHY = std_fea.available()

SIZING = """module t {
export @optimize module design {
    export const thickness: Length = choose in 4 mm .. 16 mm
        minimizing nominal(parts.mass_g)
        subject to [check.beam.converged, check.beam.safety >= 3]
        with (method: golden(tolerance: 0.5 mm));
}
export @cad module parts {
    import std.cad as cad;
    import std.material as mat;
    export const bar = mat.assign(cad.translate(cad.box(size: [100 mm, 10 mm, design.thickness]), x: 50 mm),
                                  mat.named("6061-t6"));
    export const mass_g = mat.mass(bar);
}
export @test module check {
    import std.fea as fea;
    export const beam = fea.static(part: parts.bar, supports: ["-x"],
        loads: [fea.force(on: "+x", force: [0 N, 0 N, -100 N])], mesh: 5 mm, levels: 2, tolerance: 0.25);
}
}"""


def topo(extra: str = "", volume: str = "0.4", iterations: str = "") -> str:
    return wrap(f"""export @cad module m {{
    import std.material as mat;
    export const al = mat.named("6061-t6");
}}
export @test module concept {{
    import std.fea as fea;
    export const layout = fea.topology(width: 120 mm, height: 40 mm, thickness: 5 mm, material: m.al,
        supports: ["left"], loads: [fea.point_force(at: [120 mm, 20 mm], force: [0 N, -1000 N])],
        volume_fraction: {volume}, resolution: 2 mm{iterations}{extra});
}}""")


@unittest.skipUnless(OK, WHY)
class FeaInTheLoop(unittest.TestCase):
    def test_thickness_sized_by_stress(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "design.dp"
            f.write_text(SIZING, encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = main(["resolve", str(f)])
            self.assertEqual(code, 0, out.getvalue())
            entry = json.loads((Path(tmp) / "daponte.choices").read_text(encoding="utf-8"))["choices"]["design.thickness"]
        # beam theory: sigma = 6 P L / (b t^2) <= 276 MPa / 3  ->  t >= 8.1 mm (FEA sees a little more at the root)
        self.assertGreater(entry["value"]["si"], 0.0070)
        self.assertLess(entry["value"]["si"], 0.0095)
        self.assertTrue(any(c["feasible"] is False for c in entry["candidates"]))  # thinner bars were rejected


@needs_cad
class Topology(unittest.TestCase):
    def test_solid_compliance_matches_beam_theory(self):
        v = values(topo(volume="1", iterations=", iterations: 1"))
        E, nu, t, h, L, P = 68.9e3, 0.33, 5.0, 40.0, 120.0, 1000.0
        I = t * h ** 3 / 12
        shear = P * L / (5 / 6 * E / (2 * (1 + nu)) * t * h)
        expect = P * (P * L ** 3 / (3 * E * I) + shear)  # N mm
        self.assertAlmostEqual(v["concept.layout"].compliance[-1], expect, delta=0.03 * expect)

    def test_layout_meets_the_volume_and_improves(self):
        layout = values(topo())["concept.layout"]
        self.assertAlmostEqual(layout.volume, 0.4, delta=0.005)
        self.assertTrue(layout.converged)
        self.assertLess(layout.compliance[-1], layout.compliance[0])
        self.assertIn("not a manufacturable or verified part", layout.report())
        # material gathers along the top and bottom edges at the support, where bending stress is highest
        self.assertGreater(layout.density[0][0], 0.9)
        self.assertGreater(layout.density[-1][0], 0.9)
        self.assertLess(layout.density[len(layout.density) // 2][1], 0.5)

    def test_inputs(self):
        self.assertEqual(check_text(topo().replace('supports: ["left"]', 'supports: ["corner"]')).diags.codes(),
                         ["FEA_SELECTION_INVALID"])
        self.assertEqual(check_text(topo().replace("at: [120 mm, 20 mm]", "at: [120 mm]")).diags.codes(),
                         ["TYPE_MISMATCH"])

    def test_build_writes_the_concept_as_svg(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "topo.dp"
            f.write_text(topo(), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["build", str(f), "--out", tmp]), 0)
            svg = (Path(tmp) / "concept_layout.svg").read_text(encoding="utf-8")
        self.assertIn("not a manufacturable or verified part", svg)


if __name__ == "__main__":
    unittest.main()
