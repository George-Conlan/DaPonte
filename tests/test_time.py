"""Clocks, timestamps, clock mappings and measurements (spec 6.6)."""

import unittest

from helpers import check_text, codes, values, wrap

CLOCKS = "clock board;\nclock laptop;\nconst t0 = timestamp(12.5 s, clock: board);\nconst t1 = timestamp(12.52 s, clock: board);\n"
READING = ('const reading = measurement(value: 31.5 deg, at: t0, sensor: "shoulder encoder", '
           'calibration: "cal-2026-11-02", sigma: 0.2 deg);\n')


def v(src: str) -> dict:
    return values(wrap(CLOCKS + src))


class Timestamps(unittest.TestCase):
    def test_arithmetic_on_one_clock(self):
        r = v("export const dt = t1 - t0;\nexport const later = (t0 + 100 ms).time;\n"
              "export const earlier = (t0 - 0.5 s).time;\nexport const first = t0 < t1;")
        self.assertAlmostEqual(r["dt"].n, 0.02)
        self.assertAlmostEqual(r["later"].n, 12.6)
        self.assertAlmostEqual(r["earlier"].n, 12.0)
        self.assertIs(r["first"], True)

    def test_two_clocks_need_a_mapping(self):
        src = CLOCKS + "const t2 = timestamp(1 s, clock: laptop);\nconst bad = t2 - t0;"
        r = check_text(wrap(src))
        self.assertEqual(r.diags.codes(), ["CLOCK_MISMATCH"])
        self.assertIn("clock_map(from: board, to: laptop", r.diags.items[0].help)
        self.assertEqual(codes(wrap(CLOCKS + "const t2 = timestamp(1 s, clock: laptop);\nconst b = t2 < t0;")),
                         ["CLOCK_MISMATCH"])

    def test_mapping(self):
        r = v("const sync = clock_map(from: board, to: laptop, offset: 3.2 s, drift: 0.00002);\n"
              "export const on_laptop = sync.apply(t1).time;\nexport const back = sync.inverse().apply(sync.apply(t1)).time;\n"
              "const t2 = timestamp(20 s, clock: laptop);\nexport const gap = t2 - sync.apply(t0);")
        self.assertAlmostEqual(r["on_laptop"].n, 12.52 * 1.00002 + 3.2)
        self.assertAlmostEqual(r["back"].n, 12.52)
        self.assertAlmostEqual(r["gap"].n, 20 - (12.5 * 1.00002 + 3.2))

    def test_misuse(self):
        self.assertEqual(codes(wrap(CLOCKS + "const b = t0 + t1;")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap(CLOCKS + "const b = t0 + 3 mm;")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap(CLOCKS + "const b = 3 s - t0;")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap(CLOCKS + "const m = clock_map(from: board, to: board, offset: 1 s);")),
                         ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap(CLOCKS + "const m = clock_map(from: board, to: laptop, offset: 1 s);\n"
                                    "const t2 = timestamp(1 s, clock: laptop);\nconst x = m.apply(t2);")),
                         ["CLOCK_MISMATCH"])
        self.assertEqual(codes(wrap("const t = timestamp(1 s, clock: nowhere);")), ["NAME_UNDEFINED"])
        self.assertEqual(codes(wrap("frame base;\nconst t = timestamp(1 s, clock: base);")), ["TYPE_MISMATCH"])

    def test_declared_types(self):
        self.assertEqual(codes(wrap(CLOCKS + "const a: Timestamp<board> = t0;")), [])
        self.assertEqual(codes(wrap(CLOCKS + "const a: Timestamp<laptop> = t0;")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap(CLOCKS + "const a: Timestamp<nowhere> = t0;")), ["CLOCK_UNKNOWN"])


class Measurements(unittest.TestCase):
    def test_parts_and_age(self):
        r = v(READING + "export const val = reading.value;\nexport const age = reading.age(t1);\n"
              "export const who = reading.sensor;\nexport const cal = reading.calibration;\n"
              "export const sig = match reading.sigma { some(x) => x, none => 0 deg };\n"
              "export const bnd = match reading.bound { some(x) => x, none => -1 deg };")
        self.assertAlmostEqual(r["val"].n, 0.5497787143782138)
        self.assertAlmostEqual(r["age"].n, 0.02)
        self.assertEqual([r["who"], r["cal"]], ["shoulder encoder", "cal-2026-11-02"])
        self.assertAlmostEqual(r["sig"].n, 0.0034906585039886592)
        self.assertAlmostEqual(r["bnd"].n, -0.017453292519943295)

    def test_generic_freshness_check(self):
        src = (READING + "fn fresh(m: Measurement<Angle>, now: Timestamp<board>, max_age: Time) -> Bool = "
               "m.age(now) <= max_age;\nexport const ok = fresh(reading, t1, 50 ms);\n"
               "export const stale = fresh(reading, t1, 10 ms);")
        r = v(src)
        self.assertIs(r["ok"], True)
        self.assertIs(r["stale"], False)

    def test_exactly_one_kind_of_uncertainty(self):
        base = ('const m = measurement(value: 1 deg, at: t0, sensor: "enc", calibration: "c1"{u});')
        self.assertEqual(codes(wrap(CLOCKS + base.format(u=""))), ["MEASUREMENT_UNCERTAINTY_INVALID"])
        self.assertEqual(codes(wrap(CLOCKS + base.format(u=", sigma: 1 deg, bound: 2 deg"))),
                         ["MEASUREMENT_UNCERTAINTY_INVALID"])
        self.assertEqual(codes(wrap(CLOCKS + base.format(u=", bound: 2 deg"))), [])
        self.assertEqual(codes(wrap(CLOCKS + base.format(u=", sigma: 2 mm"))), ["TYPE_UNIT_MISMATCH"])

    def test_measurement_is_not_a_plain_value_or_a_tolerance(self):
        self.assertEqual(codes(wrap(CLOCKS + READING + "const x = reading + 1 deg;")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap(CLOCKS + 'const m = measurement(value: 1 deg ± 0.1 deg, at: t0, sensor: "e", '
                                    'calibration: "c", sigma: 1 deg);')), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap(CLOCKS + READING + "const t2 = timestamp(1 s, clock: laptop);\n"
                                    "const a = reading.age(t2);")), ["CLOCK_MISMATCH"])


if __name__ == "__main__":
    unittest.main()
