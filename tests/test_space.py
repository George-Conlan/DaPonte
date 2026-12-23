"""Space and megastructures (roadmap item 126; std.space written in Da Ponte since item 168): orbits against textbook
figures (the ISS, geostationary orbit, the Earth-Mars Hohmann transfer), the solar constant and Earth's blackbody
temperature, the statite limit, the rigid shell's impossibility, and the Dyson swarm reference."""

import math
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap

ROOT = Path(__file__).resolve().parents[1]
L_SUN = 3.828e26


def run(body: str) -> dict:
    return values(wrap("    import std.space as space;\n" + body))


class Space(unittest.TestCase):
    def test_orbits(self):
        sidereal = 86164.0905
        v = run(f"""    const earth = space.body("earth");
    export const iss = space.orbit(earth, altitude: 400 km);
    export const ground = space.orbit(earth, altitude: 0 km);
    export const geo = space.orbit(earth, radius: {(3.986004418e14 * (sidereal / (2 * math.pi)) ** 2) ** (1 / 3)} m);
    export const mars = space.hohmann(space.body("sun"), inner: 1 AU, outer: 1.524 AU);""")
        iss = v["iss"].fields
        self.assertAlmostEqual(iss["speed"].n, 7672.6, delta=1)  # the ISS
        self.assertAlmostEqual(iss["period"].n / 60, 92.4, delta=0.1)
        self.assertAlmostEqual(v["geo"].fields["period"].n, sidereal, places=6)
        ground = v["ground"].fields
        self.assertAlmostEqual(ground["escape"].n, math.sqrt(2) * ground["speed"].n, places=9)
        m = v["mars"].fields
        self.assertAlmostEqual(m["delta_v"].n / 1000, 5.6, delta=0.05)  # Earth to Mars, about 5.6 km/s
        self.assertAlmostEqual(m["time"].n / 86400, 259, delta=1)
        self.assertIn("impulsive burns", m["report"])

    def test_sunlight_and_sails(self):
        v = run("""    export const earth = space.sunlight(distance: 1 AU, absorptivity: 0.7, emissivity: 1);
    export const mirror = space.sail(areal_density: 1 [g/m^2], reflectivity: 1);""")
        e = v["earth"].fields
        self.assertAlmostEqual(e["flux"].n, 1361, delta=1)  # the solar constant
        self.assertAlmostEqual(e["temperature"].n, 255, delta=1)  # Earth's blackbody temperature, albedo 0.3
        s = v["mirror"].fields
        self.assertAlmostEqual(s["statite_limit"].n * 1000, 1.53, delta=0.01)  # the classic 1.53 g/m^2
        self.assertAlmostEqual(s["lightness"].n, s["statite_limit"].n / 0.001, places=9)
        self.assertTrue(s["hovers"])

    def test_language(self):
        v = run("""    export const leo = space.orbit(space.body("earth"), altitude: 400 km);
    export const v = leo.speed;""")
        self.assertAlmostEqual(v["v"].n, 7672.6, delta=1)
        for bad in ('space.orbit(space.body("earth"), radius: 1000 km)',
                    'space.orbit(space.body("earth"), radius: 7000 km, altitude: 400 km)',
                    'space.body("pluto")'):
            r = check_text(wrap(f"    import std.space as space;\n    const x = {bad};"))
            evaluate(r)
            self.assertEqual(r.diags.codes(), ["SPACE_INVALID"], bad)

    def test_dyson_swarm_reference(self):
        v = values((ROOT / "examples" / "dyson_swarm.dp").read_text(encoding="utf-8"))
        self.assertEqual(v["shell"].status, "fail")  # hundreds of GPa against a few
        self.assertGreater(v["close_in"].fields["temperature"].n, v["at_earth"].fields["temperature"].n)
        self.assertFalse(v["heavy_sail"].fields["hovers"])
        self.assertTrue(v["light_sail"].fields["hovers"])
        sw = v["swarm"].fields
        self.assertLess(sw["mercury_share"].n, 1e-3)  # a thin swarm is a small part of Mercury
        self.assertAlmostEqual(sw["power"].n, 0.01 * L_SUN * 0.2, places=-15)
        self.assertIn("feasibility scaling only", sw["report"])


if __name__ == "__main__":
    unittest.main()
