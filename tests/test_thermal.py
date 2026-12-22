"""std.thermal (roadmap item 196c), written in Veyra: steady heat networks against answers worked here by hand.
Conduction in series and parallel; a heat that grows with temperature (copper) against its closed form, and the
runaway past which there is none; free convection against Incropera's worked cases (Churchill and Chu with the
book's air properties); radiation against the quartic solved by bisection; the rating that brings a node to its
limit; and the networks it refuses."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

HEAD = "    import std.thermal as th;\n    const air = [th.fixed(\"air\", 25 degC)];\n"


def run(body: str) -> dict:
    return values(wrap(HEAD + body))


def at(v: dict, path: str):
    """A record's field by its dotted path, from a test's values."""
    name, *rest = path.split(".")
    x = v[name]
    for f in rest:
        x = x.fields[f]
    return x


def kelvin(q) -> float:
    """A temperature value (degC or K) in kelvin."""
    return q.n


def refused(body: str) -> str:
    bad = check_text(wrap(HEAD + body))
    if bad.ok:
        evaluate(bad)
    codes = bad.diags.codes()
    assert codes == ["THERMAL_INVALID"], codes
    return bad.diags.items[0].message


class Thermal(unittest.TestCase):
    def test_conduction(self):
        """12 W through 2.5 W/K then two 5 W/K paths in parallel: 4.8 K then 1.2 K; the heat through each link."""
        v = run("""    const links = [th.link("coil", "core", 2.5 [W/K]), th.link("core", "air", 5 [W/K]), th.link("core", "air", 5 [W/K])];
    export const net = th.solve(links, [th.heat("coil", 12 W)], air);
    export const coil = th.temperature(net, "coil");
    export const core = th.temperature(net, "core");""")
        self.assertAlmostEqual(kelvin(v["coil"]), 298.15 + 6.0, places=9)
        self.assertAlmostEqual(kelvin(v["core"]), 298.15 + 1.2, places=9)
        self.assertEqual([round(f.n, 9) for f in at(v, "net.flows")], [12.0, 6.0, 6.0])
        self.assertEqual(at(v, "net.hottest"), "coil")

    def test_formulas(self):
        v = run("""    export const s = th.slab(200 [W/m/K], 0.01 [m^2], 5 mm);
    export const c = th.shell(1 [W/m/K], 10 mm, 20 mm, 100 mm);
    export const f = th.contact(2500 [W/m^2/K], 0.004 [m^2]);""")
        self.assertAlmostEqual(v["s"].n, 200 * 0.01 / 0.005, places=9)
        self.assertAlmostEqual(v["c"].n, 2 * math.pi * 1 * 0.1 / math.log(2), places=9)
        self.assertAlmostEqual(v["f"].n, 10.0, places=9)

    def test_copper(self):
        """Copper's loss grows 0.393 % per kelvin above 20 degC: d = 6 (1 + 0.00393 (d + 5)) for 0.5 K/W from 25 degC."""
        v = run("""    const links = [th.link("coil", "air", 2 [W/K])];
    export const net = th.solve(links, [th.heat("coil", 12 W, coefficient: 0.00393 [1/K])], air);
    export const coil = th.temperature(net, "coil");""")
        d = 6 * (1 + 0.00393 * 5) / (1 - 6 * 0.00393)
        self.assertAlmostEqual(kelvin(v["coil"]) - 298.15, d, places=6)
        self.assertAlmostEqual(at(v, "net.heats")[1].n, 2 * d, places=6)

    def test_runaway(self):
        """A heat growing 5 W per kelvin through 1 W/K has no steady state, and says so."""
        v = run("""    export const net = th.solve([th.link("coil", "air", 1 [W/K])], [th.heat("coil", 100 W, coefficient: 0.05 [1/K])], air);""")
        self.assertFalse(at(v, "net.ok"))
        self.assertIn("thermal runaway", at(v, "net.problems")[0])

    def hand_h(self, nu_coeff, pr_coeff, size, ts, ta, k, nu, alpha, pr):
        ra = 9.8 * (1 / ((ts + ta) / 2)) * (ts - ta) * size ** 3 / (nu * alpha)
        n = (nu_coeff + 0.387 * ra ** (1 / 6) / (1 + (pr_coeff / pr) ** (9 / 16)) ** (8 / 27)) ** 2
        return n * k / size

    def test_free_convection(self):
        """Incropera's cases with its Table A.4 air at the film temperature: a 100 mm horizontal pipe at 165 degC in
        23 degC air (Example 9.3, 367 K film) and a 0.71 m tall vertical plate at 232 degC (Example 9.2, 400 K)."""
        v = run("""    export const pipe = th.cylinder_h(100 mm, 165 degC, 23 degC);
    export const door = th.plate_h(0.71 m, 232 degC, 23 degC);""")
        pipe = self.hand_h(0.60, 0.559, 0.1, 438.15, 296.15, 0.0313, 22.8e-6, 32.8e-6, 0.697)
        door = self.hand_h(0.825, 0.492, 0.71, 505.15, 296.15, 0.0338, 26.41e-6, 38.3e-6, 0.690)
        self.assertAlmostEqual(v["pipe"].n, pipe, delta=0.02 * pipe)
        self.assertAlmostEqual(v["door"].n, door, delta=0.03 * door)

    def test_radiation(self):
        """10 W radiated from 0.01 m^2 at emissivity 0.9 to 25 degC surroundings: the quartic, by bisection."""
        v = run("""    export const net = th.solve([th.radiation("plate", "air", area: 0.01 [m^2], emissivity: 0.9)], [th.heat("plate", 10 W)], air);
    export const plate = th.temperature(net, "plate");""")
        lo, hi = 298.15, 2000.0
        for _ in range(200):
            mid = (lo + hi) / 2
            if 0.9 * 5.670374419e-8 * 0.01 * (mid ** 4 - 298.15 ** 4) < 10:
                lo = mid
            else:
                hi = mid
        self.assertAlmostEqual(kelvin(v["plate"]), lo, delta=1e-4)

    def test_rating(self):
        """The rating's factor brings the node to its limit, and the heat it reports is what the network carries."""
        v = run("""    const links = [th.link("coil", "core", 2.5 [W/K]), th.link("core", "case", 10 [W/K]),
                   th.free_cylinder("case", "air", diameter: 100 mm, length: 40 mm),
                   th.radiation("case", "air", area: 0.015 [m^2], emissivity: 0.85)];
    const heats = [th.heat("coil", 12 W, coefficient: 0.00393 [1/K]), th.heat("core", 2 W)];
    export const r = th.rating(links, heats, air, node: "coil", limit: 120 degC, scaled: "coil");""")
        self.assertAlmostEqual(kelvin(at(v, "r.network.temperatures")[1]), 393.15, delta=1e-6)
        self.assertAlmostEqual(at(v, "r.power").n, at(v, "r.network.heats")[1].n, places=9)
        self.assertAlmostEqual(at(v, "r.network.flows")[0].n, at(v, "r.power").n, delta=1e-6)
        self.assertAlmostEqual(at(v, "r.network.total").n, at(v, "r.network.flows")[2].n + at(v, "r.network.flows")[3].n, delta=1e-6)
        self.assertAlmostEqual(at(v, "r.power").n, 12 * at(v, "r.scale").n * (1 + 0.00393 * 100), places=9)

    def test_refused(self):
        self.assertIn("held at a temperature", refused("""    export const n = th.solve([th.link("a", "b", 1 [W/K])], [th.heat("a", 1 W)], []);"""))
        self.assertIn("c and d are not", refused("""    export const n = th.solve([th.link("a", "air", 1 [W/K]), th.link("c", "d", 1 [W/K])], [th.heat("a", 1 W)], air);"""))
        self.assertIn("two different nodes", refused("""    export const l = th.link("a", "a", 1 [W/K]);"""))
        self.assertIn("no node", refused("""    export const t = th.temperature(th.solve([th.link("a", "air", 1 [W/K])], [], air), "b");"""))


if __name__ == "__main__":
    unittest.main()
