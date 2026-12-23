"""Typed IR lowering (spec 8.2)."""

import unittest
from pathlib import Path

from helpers import check_text, wrap

from daponte import ir
from daponte.driver import check_file

ROOT = Path(__file__).resolve().parents[1]


def lower(src: str) -> ir.Program:
    r = check_text(src)
    assert r.ok, [d.render() for d in r.diags]
    syms = [s for s in r.checker.symbols if s.kind in ("fn", "const")]
    return ir.lower(r.checker, syms)


class Lowering(unittest.TestCase):
    def test_controller_example(self):
        r = check_file(ROOT / "examples/controller_math.dp")
        syms = [s for s in r.checker.symbols if s.kind in ("fn", "const") and r.in_entry(s)]
        p = ir.lower(r.checker, syms)
        self.assertEqual(sorted(p.functions), ["clamp_angle", "next_mode", "smooth", "step_toward"])
        self.assertEqual(p.skipped, {})
        self.assertEqual(p.records["Limits"].fields[2][1].qkind, "angular_velocity")
        self.assertEqual(p.enums["Mode"].variants, ("hold", "track", "stop"))

    def test_quantities_become_si_numbers(self):
        p = lower(wrap("export const a = 180 mm;\nexport const b = 90 deg;"))
        self.assertAlmostEqual(p.constants["a"].value.value, 0.18)
        self.assertAlmostEqual(p.constants["b"].value.value, 1.5707963267948966)
        self.assertEqual(p.constants["a"].type.dim, (1, 0, 0, 0, 0, 0, 0))

    def test_named_and_default_arguments_are_put_in_order(self):
        p = lower(wrap("fn f(a: Length, b: Length = 2 m) -> Length = a - b;\nexport const x = f(b: 5 m, a: 1 m);\n"
                       "export const y = f(3 m);"))
        x, y = p.constants["x"].value, p.constants["y"].value
        self.assertEqual([arg.value for arg in x.args], [1.0, 5.0])
        self.assertEqual([arg.value for arg in y.args], [3.0, 2.0])

    def test_tolerances_lower_to_nominal(self):
        p = lower(wrap("export const l = 180 mm ± 0.1 mm;"))
        self.assertAlmostEqual(p.constants["l"].value.value, 0.18)

    def test_tolerance_analysis_stays_on_the_host(self):
        p = lower(wrap("export const u = upper(180 mm ± 0.1 mm);"))
        self.assertIn("u", p.skipped)
        self.assertIn("host", p.skipped["u"][0])

    def test_statements_lower(self):
        p = lower(wrap("fn f(n: Int) -> Int {\n var acc = 0;\n for i in 0..n { if i > 1 { acc = acc + i; } }\n"
                       " return acc;\n}"))
        body = p.functions["f"].body
        self.assertIsInstance(body[0], ir.Let)
        self.assertIsInstance(body[1], ir.ForRange)
        self.assertIsInstance(body[1].body[0], ir.IfThen)
        self.assertIsInstance(body[1].body[0].then[0], ir.Set)

    def test_domain_values_are_host_only(self):
        from daponte import std_cad
        if not std_cad.available():
            self.skipTest("CadQuery is not installed")
        p = lower(wrap("@cad module parts {\n import std.cad as cad;\n"
                       " export const b = cad.box(size: [1 m, 1 m, 1 m]);\n}"))
        self.assertIn("parts.b", p.skipped)

    def test_dump_is_readable(self):
        r = check_file(ROOT / "examples/controller_math.dp")
        syms = [s for s in r.checker.symbols if s.kind in ("fn", "const") and r.in_entry(s)]
        text = ir.dump(ir.lower(r.checker, syms))
        self.assertIn("fn @step_toward(current: Angle", text)
        self.assertIn("let max_step: Angle", text)
        self.assertIn("for i in 0 ..< count:", text)


if __name__ == "__main__":
    unittest.main()
