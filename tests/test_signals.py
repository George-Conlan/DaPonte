"""Rate-typed signals and latency budgets (roadmap item 74; spec 6.9, N09, N10): the rate is part of the
type, conversions are explicit and state their delay, and budgets add up declared latencies."""

import unittest

from helpers import check_text, evaluate, values, wrap

GLOVE = """import std.signal as sig;
export const raw = sig.source("glove.raw", sample: 0 deg, rate: 500 Hz, latency: 4 ms, max_age: 30 ms);
"""


def model(body: str) -> str:
    return wrap("module arm {\n" + GLOVE + body + "\n}")


def codes(src: str) -> list:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Rates(unittest.TestCase):
    def test_N09_connecting_500_hz_to_a_100_hz_input(self):
        use = "fn servo_input(s: Signal<Angle, 100 Hz>) -> Signal<Angle, 100 Hz> = s;\n"
        r = check_text(model(use + "export const cmd = servo_input(raw);"))
        self.assertEqual(r.diags.codes(), ["SIGNAL_RATE_MISMATCH"])
        self.assertIn('sig.resample(s, to: 100 Hz', "\n".join(d.render() for d in r.diags))
        v = values(model(use + 'export const cmd = servo_input(sig.resample(raw, to: 100 Hz, policy: "decimate"));'))
        self.assertEqual(v["arm.cmd"].rate, 100)

    def test_rate_is_part_of_the_declared_type(self):
        self.assertEqual(check_text(model("const s: Signal<Angle, 200 Hz> = raw;")).diags.codes(),
                         ["SIGNAL_RATE_MISMATCH"])
        self.assertEqual(check_text(model("const s: Signal<Angle, 0.5 kHz> = raw;")).diags.codes(), [])
        self.assertEqual(check_text(model("const s: Signal<Length, 500 Hz> = raw;")).diags.codes(),
                         ["TYPE_UNIT_MISMATCH"])

    def test_rates_must_be_literal(self):
        self.assertEqual(check_text(model("const r = 100 Hz;\nconst s = sig.resample(raw, to: r, policy: \"linear\");"))
                         .diags.codes(), ["SIGNAL_RATE_NOT_CONSTANT"])

    def test_decimate_needs_a_whole_ratio(self):
        self.assertEqual(check_text(model('const s = sig.resample(raw, to: 300 Hz, policy: "decimate");')).diags.codes(),
                         ["SIGNAL_RESAMPLE_INVALID"])
        self.assertEqual(check_text(model('const s = sig.resample(raw, to: 300 Hz, policy: "nearest");')).diags.codes(),
                         ["TYPE_MISMATCH"])

    def test_events_convert_explicitly(self):
        body = """export const button = sig.event("estop.button", sample: false, latency: 1 ms);
fn wants(s: Signal<Bool, 100 Hz>) -> Signal<Bool, 100 Hz> = s;
"""
        self.assertEqual(check_text(model(body + "const x = wants(button);")).diags.codes(), ["TYPE_MISMATCH"])
        v = values(model(body + "export const x = wants(sig.sample(button, rate: 100 Hz));\n"
                         "export const lat = x.latency;"))
        self.assertAlmostEqual(v["arm.lat"].n, 0.001 + 0.01)

    def test_members(self):
        v = values(model("export const r = raw.rate; export const a = raw.max_age;"))
        self.assertEqual(v["arm.r"].n, 500)
        self.assertAlmostEqual(v["arm.a"].value.n, 0.03)


class Budgets(unittest.TestCase):
    PATH = """export const fast = sig.resample(raw, to: 1000 Hz, policy: "hold_last");
export const cmd = sig.stage(fast, name: "retarget", latency: 6 ms);
export const bus = sig.stage(cmd, name: "servo bus", latency: 3 ms, output: 0 deg);
"""

    def test_N10_budget_over_the_deadline(self):
        r = check_text(model(self.PATH + "export const b = sig.latency_budget(from: raw, to: bus, deadline: 10 ms);"))
        self.assertTrue(r.ok)
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["LATENCY_BUDGET_EXCEEDED"])
        text = "\n".join(d.render() for d in r.diags)
        self.assertIn("11 ms", text)  # 2 ms hold_last at 500 Hz + 6 ms + 3 ms
        self.assertIn("retarget: 6 ms", text)

    def test_N10_passing_budget_is_labelled_declared(self):
        v = values(model(self.PATH + "export const b = sig.latency_budget(from: raw, to: bus, deadline: 25 ms);\n"
                         "export const label = b.label; export const total = b.total;"))
        self.assertEqual(v["arm.label"], "declared")
        self.assertAlmostEqual(v["arm.total"].n, 0.011)
        self.assertIn("(declared)", v["arm.b"].report())

    def test_a_budget_needs_a_real_path(self):
        other = 'export const other = sig.source("imu", sample: 0 deg, rate: 500 Hz);\n'
        self.assertEqual(codes(model(self.PATH + other + "const b = sig.latency_budget(from: other, to: bus, "
                                     "deadline: 25 ms);")), ["LATENCY_PATH_INVALID"])


if __name__ == "__main__":
    unittest.main()
