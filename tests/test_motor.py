"""Electric motors (roadmap item 105): a PMSM's torque-speed envelope against closed forms, reluctance torque,
field weakening, efficiency with losses, and the inverter checks."""

import math
import unittest

from helpers import check_text, codes, evaluate, values, wrap

from daponte import motor as M

SPM = M.Pmsm("spm", 4, 0.05, 0.2e-3, 0.2e-3, 0.0, 400)
V = 400 / math.sqrt(3)


def model(body: str) -> str:
    return wrap(f"""    import std.motor as mot;
    export const m = mot.pmsm(name: "ipm", pole_pairs: 4, flux: 0.05 Wb, ld: 0.2 mH, lq: 0.5 mH, resistance: 20 mohm,
                              max_current: 400 A, iron: 0.0001, drag: 0.01 [N*m*s]);
    {body}""")


class Motor(unittest.TestCase):
    def test_surface_magnet_closed_forms(self):
        self.assertAlmostEqual(SPM.max_torque(1.0, V)[0], 1.5 * 4 * 0.05 * 400, places=6)
        base = V / math.hypot(0.2e-3 * 400, 0.05) / 4  # R = 0: |v| = w_e sqrt((L I)^2 + psi^2)
        self.assertAlmostEqual(SPM.base_speed(V), base, delta=1e-6 * base)
        # beyond base speed the torque falls but power keeps rising for a while: field weakening at work
        t1, t2 = SPM.max_torque(1.2 * base, V), SPM.max_torque(1.6 * base, V)
        self.assertLess(t2[0], t1[0])
        self.assertLess(t2[1], t1[1] - 1)  # more negative d-axis current
        self.assertGreater(t2[0] * 1.6, t1[0] * 1.2)

    def test_reluctance_torque_with_saliency(self):
        v = values(model("export const env = mot.envelope(m, dc_voltage: 400 V, max_speed: 15000 rpm);\n"
                         "    export const peak = env.peak_torque;"))
        # Lq > Ld adds reluctance torque: more than the magnet alone at the same current
        self.assertGreater(v["peak"].n, 1.5 * 4 * 0.05 * 400)
        self.assertIn("base speed", v["env"].report())

    def test_efficiency_accounts_for_losses(self):
        v = values(model("export const eta = mot.efficiency(m, torque: 60 [N*m], speed: 3000 rpm, dc_voltage: 400 V);"))
        mm = M.Pmsm("ipm", 4, 0.05, 0.2e-3, 0.5e-3, 0.02, 400, 1e-4, 0.01)
        w = 3000 * 2 * math.pi / 60
        i_d, i_q = mm.operating_point(60, w, V)
        self.assertAlmostEqual(mm.torque(i_d, i_q), 60, places=6)
        self.assertAlmostEqual(v["eta"].n, 60 * w / (60 * w + mm.losses(i_d, i_q, w)), places=9)
        self.assertTrue(0.9 < v["eta"].n < 1)

    def test_inverter_check(self):
        v = values(model("""export const fine = mot.inverter_check(m, dc_voltage: 400 V, max_speed: 9000 rpm,
                                             inverter_current: 450 A, device_voltage: 650 V);
    export const hot = mot.inverter_check(m, dc_voltage: 400 V, max_speed: 15000 rpm, inverter_current: 300 A,
                                          device_voltage: 450 V);"""))
        self.assertEqual(v["fine"].status, "pass", v["fine"].message)
        msg = v["hot"].message
        self.assertEqual(v["hot"].status, "fail")
        for words in ("exceeds the inverter", "20% margin", "back-EMF"):
            self.assertIn(words, msg)

    def test_mistakes(self):
        self.assertIn("TYPE_MISMATCH", codes(model("").replace("flux: 0.05 Wb", "flux: 0.05 V")))
        r = check_text(model("const e = mot.efficiency(m, torque: 900 [N*m], speed: 3000 rpm, dc_voltage: 400 V);"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["MOTOR_INVALID"])


if __name__ == "__main__":
    unittest.main()
