"""Text basics (roadmap item 15): joining, equality, and writing values out with units."""

import unittest

from helpers import check_text, codes, values, wrap

from daponte import units


def v(src: str) -> dict:
    return values(wrap(src))


class Text(unittest.TestCase):
    def test_join_and_compare(self):
        r = v('export const a = "reach: " + "400 mm";\nexport const b = "ab" + "c" == "abc";\n'
              'export const c = "a" != "b";')
        self.assertEqual(r["a"], "reach: 400 mm")
        self.assertIs(r["b"], True)
        self.assertIs(r["c"], True)

    def test_text_of_values(self):
        r = v("enum Mode { hold, track }\n"
              "export const a = text(400 mm);\nexport const b = text(3);\nexport const c = text(true);\n"
              "export const d = text(Mode.track);\nexport const e = text(180 mm ± 0.15 mm);\n"
              'export const f = text("as is");\nexport const g = text(2 ^ 62 + 1);')
        self.assertEqual([r[k] for k in "abcdefg"],
                         ["400 mm", "3", "true", "track", "180 mm ± 0.15 mm", "as is", str(2**62 + 1)])

    def test_units_and_digits(self):
        r = v('export const a = text(400 mm, unit: "cm", digits: 1);\n'
              'export const b = text(120 [deg/s], unit: "rad/s", digits: 3);\n'
              'export const c = text(9.81 [m/s^2], unit: "m/s^2", digits: 0);\n'
              'export const d = text(2.5, digits: 2);\n'
              'export const e = text(180 mm + 0.2 mm - 0 mm tol, unit: "mm", digits: 2);\n'
              'export const f = text(1.2 [N*m], unit: "N*m");')
        self.assertEqual([r[k] for k in "abcdef"],
                         ["40.0 cm", "2.094 rad/s", "10 m/s^2", "2.50", "180.00 mm +0.20/-0.00 mm", "1.2 N·m"])

    def test_messages_in_results(self):
        src = ('fn check(d: Length) -> Result<Length, Text> =\n'
               '    if d > 300 mm { err("target is " + text(d, unit: "mm", digits: 0) + " away; reach is 300 mm") }\n'
               '    else { ok(d) };\n'
               'export const r = check(412.4 mm);\n'
               'export const why = match r { ok(x) => "fine", err(m) => m };')
        self.assertEqual(v(src)["why"], "target is 412 mm away; reach is 300 mm")

    def test_errors_say_what_to_write(self):
        r = check_text(wrap('const a = "reach: " + 3 mm;'))
        self.assertEqual(r.diags.codes(), ["TYPE_MISMATCH"])
        self.assertIn("text(reach)", r.diags.items[0].help)
        self.assertEqual(codes(wrap('const a = "a" < "b";')), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap('const a = text(3 mm, unit: "furlong");')), ["UNIT_UNKNOWN"])
        self.assertEqual(codes(wrap('const a = text(3 mm, unit: "s");')), ["TYPE_UNIT_MISMATCH"])
        self.assertEqual(codes(wrap('const a = text(3 mm, digits: 2.5);')), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap('const a = text(true, unit: "mm");')), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap("const a = text([1, 2]);")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap("const a = text(1, 2);")), ["ARGUMENT_COUNT"])

    def test_unit_parse(self):
        self.assertEqual(units.parse("deg/s").dim, units.dim(T=-1))
        self.assertEqual(units.parse("N*m").dim, units.dim(M=1, L=2, T=-2))
        for bad in ("", "m//s", "*m", "m/", "furlong", "m^x"):
            self.assertIsNone(units.parse(bad), bad)


if __name__ == "__main__":
    unittest.main()
