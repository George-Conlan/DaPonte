"""std.linkage (roadmap item 145; written in Da Ponte since item 168): four-bars and slider-cranks. Checked against what
must hold whatever the code: the loop closes (every link keeps its length) on both branches, Grashof's rule picks
what can turn, the slider's position has a closed form, and virtual work balances (input torque x input speed =
output torque x output speed)."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap


def mech(body: str) -> str:
    return wrap("@mechanics module m {\n    import std.linkage as lk;\n" + body + "\n}")


def codes(src):
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


def f(record, name):
    return record.fields[name]


class FourBar(unittest.TestCase):
    def test_the_loop_closes_on_both_branches(self):
        poses = "\n".join(f'export const {b}{k} = lk.fourbar_at(fb, input: {k} deg, branch: "{b}");'
                          for b in ("open", "crossed") for k in range(0, 360, 7))
        v = values(mech("const fb = lk.fourbar(ground: 60 mm, input: 20 mm, coupler: 70 mm, output: 50 mm);\n"
                        + poses))
        for b in ("open", "crossed"):
            for k in range(0, 360, 7):
                th = math.radians(k)
                ax, ay = 0.020 * math.cos(th), 0.020 * math.sin(th)
                bx, by = (c.n for c in f(v[f"m.{b}{k}"], "joint"))
                self.assertAlmostEqual(math.hypot(bx - ax, by - ay), 0.070, places=12)  # coupler length kept
                self.assertAlmostEqual(math.hypot(bx - 0.060, by), 0.050, places=12)    # output length kept

    def test_grashof_kinds(self):
        cases = {(60, 20, 70, 50): "crank-rocker", (20, 60, 70, 50): "double-crank",
                 (60, 50, 20, 70): "double-rocker", (60, 70, 50, 20): "rocker-crank",
                 (50, 38, 45, 40): "triple-rocker", (40, 20, 40, 20): "change-point"}
        body = "\n".join(f"export const k{i} = lk.fourbar(ground: {a} mm, input: {b} mm, coupler: {c} mm, "
                         f"output: {d} mm).kind;" for i, (a, b, c, d) in enumerate(cases))
        v = values(mech(body))
        for i, (lens, kind) in enumerate(cases.items()):
            self.assertEqual(v[f"m.k{i}"], kind, lens)

    def test_virtual_work(self):
        # input torque x input angle step = output torque x output angle step (rigid, frictionless)
        h = 0.0001
        v = values(mech("const fb = lk.fourbar(ground: 60 mm, input: 20 mm, coupler: 70 mm, output: 50 mm);\n"
                        "export const t = lk.fourbar_torque(fb, input: 40 deg, load: 2 [N*m]);\n"
                        f"export const up = lk.fourbar_at(fb, input: 40 deg + {h} rad);\n"
                        f"export const down = lk.fourbar_at(fb, input: 40 deg - {h} rad);"))
        dout = f(v["m.up"], "output").n - f(v["m.down"], "output").n
        self.assertAlmostEqual(v["m.t"].n * (2 * h), 2.0 * dout, places=7)

    def test_a_rocker_input_has_dead_points(self):
        src = mech("const fb = lk.fourbar(ground: 60 mm, input: 50 mm, coupler: 20 mm, output: 70 mm);\n"
                   "export const p = lk.fourbar_at(fb, input: 180 deg);")
        self.assertIn("LINKAGE_CANNOT_ASSEMBLE", codes(src))

    def test_sweep_and_transmission_check(self):
        v = values(mech("const fb = lk.fourbar(ground: 60 mm, input: 20 mm, coupler: 70 mm, output: 50 mm, "
                        "point: [35 mm, 20 mm]);\n"
                        "export const s = lk.fourbar_sweep(fb, samples: 36);\n"
                        "export const strict = lk.transmission_check(s, min: 40 deg);\n"
                        "export const loose = lk.transmission_check(s, min: 30 deg);\n"
                        "export const curve = s.curve;\nexport const swing = s.swing;"))
        self.assertEqual((v["m.strict"].status, v["m.loose"].status), ("fail", "pass"))
        self.assertEqual(len(v["m.curve"]), 37)
        self.assertGreater(v["m.swing"].n, 0)

    def test_refusals(self):
        self.assertIn("LINKAGE_INVALID", codes(mech("export const fb = lk.fourbar(ground: 200 mm, input: 20 mm, "
                                                    "coupler: 70 mm, output: 50 mm);")))
        self.assertIn("LINKAGE_INVALID", codes(mech("const fb = lk.fourbar(ground: 60 mm, input: 20 mm, coupler: 70 mm, "
                                                    "output: 50 mm);\nexport const p = lk.fourbar_at(fb, input: 0 deg, "
                                                    'branch: "upside");')))


class SliderCrank(unittest.TestCase):
    def test_closed_form(self):
        body = "const sc = lk.slider_crank(crank: 25 mm, rod: 80 mm, offset: 5 mm);\n" + "\n".join(
            f"export const p{k} = lk.slider_at(sc, crank: {k} deg).position;" for k in range(0, 360, 15))
        v = values(mech(body))
        for k in range(0, 360, 15):
            th = math.radians(k)
            x = 0.025 * math.cos(th) + math.sqrt(0.080 ** 2 - (0.005 - 0.025 * math.sin(th)) ** 2)
            self.assertAlmostEqual(v[f"m.p{k}"].n, x, places=12)

    def test_stroke_and_torque(self):
        v = values(mech("const p = lk.slider_crank(crank: 25 mm, rod: 80 mm);\nexport const s = p.stroke;\n"
                        "export const t = lk.slider_torque(p, crank: 90 deg, force: 100 N);"))
        self.assertAlmostEqual(v["m.s"].n, 0.050, places=6)  # twice the crank, with no offset
        self.assertAlmostEqual(v["m.t"].n, -2.5, places=6)   # at 90 deg the slider moves at the crank's radius


class WrittenInDaPonte(unittest.TestCase):
    def test_no_python_module(self):
        from daponte import domains
        from daponte.loader import STDLIB

        self.assertNotIn("std.linkage", domains.REGISTRY)
        self.assertTrue((STDLIB / "linkage.dp").is_file())


if __name__ == "__main__":
    unittest.main()
