"""Chassis stiffness and load cases (roadmap item 103b): torsional stiffness of a bar measured in FEA against
Saint-Venant theory, face displacements, and wheel loads from steady manoeuvres."""

import math
import unittest

from helpers import values, wrap

from daponte import std_fea

OK, WHY = std_fea.available()
E, NU = 205e9, 0.29  # steel 1018
A, L = 0.040, 0.600  # 40 mm square bar, 600 mm long


def bar(study: str) -> str:
    return wrap(f"""export @cad module parts {{
    import std.cad as cad;
    import std.material as mat;
    const block = cad.translate(cad.box(size: [600 mm, 40 mm, 40 mm]), x: 300 mm);
    const one = cad.hole(block, x: 580 mm, y: 12 mm, diameter: 6 mm, name: "left");
    export const beam = mat.assign(cad.hole(one, x: 580 mm, y: -12 mm, diameter: 6 mm, name: "right"),
                                   mat.named("1018"));
}}
export @test module check {{
    import std.fea as fea;
    {study}
}}""")


TWIST = ('export const s = fea.static(part: parts.beam, supports: ["-x"], loads: [fea.force(on: "left", '
         'force: [0 N, 0 N, 1000 N]), fea.force(on: "right", force: [0 N, 0 N, -1000 N])], mesh: 8 mm, levels: 2);\n'
         '    export const k = fea.torsion(s, left: "left", right: "right", force: 1000 N);\n'
         '    export const tip = fea.displacement(s, on: "left");')


@unittest.skipUnless(OK, WHY)
class Chassis(unittest.TestCase):
    def test_torsional_stiffness_against_saint_venant(self):
        v = values(bar(TWIST))
        g = E / (2 * (1 + NU))
        j = 0.1406 * A ** 4  # square section, Roark
        expect = g * j / 0.580  # twisted length: support to the holes
        self.assertAlmostEqual(v["check.k"].n, expect, delta=0.05 * expect, msg=v["check.s"].report())
        tip = [u.n for u in v["check.tip"]]
        self.assertGreater(tip[2], 0)  # the left hole moves up with its force


class LoadCases(unittest.TestCase):
    def test_wheel_loads(self):
        v = values(wrap("""    import std.vehicle as veh;
    export const car = veh.vehicle(name: "c", mass: 1500 kg, wheelbase: 2.5 m, cg_height: 0.5 m, front_share: 0.6,
                                   track: 1.5 m, drag_area: 0.6 [m^2], rolling: 0.01, tyre: veh.tyre(), drive: "front",
                                   power: 100 kW);
    export const still = veh.wheel_loads(car);
    export const corner = veh.wheel_loads(car, lateral: 1.0);
    export const stop = veh.wheel_loads(car, longitudinal: -1.0);"""))
        w = 1500 * 9.80665
        still = v["still"].loads
        self.assertAlmostEqual(still["front_left"], 0.3 * w, places=6)
        self.assertAlmostEqual(sum(still.values()), w, places=6)
        c = v["corner"].loads
        self.assertAlmostEqual(c["front_right"] + c["rear_right"] - c["front_left"] - c["rear_left"],
                               2 * w * 0.5 / 1.5, places=6)
        s = v["stop"].loads
        self.assertAlmostEqual(s["front_left"] + s["front_right"], 0.6 * w + w * 0.5 / 2.5, places=6)
        self.assertAlmostEqual(sum(c.values()), w, places=6)


if __name__ == "__main__":
    unittest.main()
