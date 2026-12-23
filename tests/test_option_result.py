"""Option<T>, Result<T, E> and match (spec 5.4)."""

import unittest

from helpers import check_text, codes, evaluate, values, wrap

from daponte.evaluator import OptVal, ResVal, fmt_value

MODE = "enum Mode { hold, track, stop }\n"


def typ(src: str, name: str) -> str:
    r = check_text(wrap(src))
    assert r.ok, [d.render() for d in r.diags]
    return str(next(s for s in r.checker.symbols if s.qualified == name).type)


class Types(unittest.TestCase):
    def test_constructors(self):
        self.assertEqual(typ("const a = some(3 mm);", "a"), "Option<Length>")
        self.assertEqual(typ("const a: Option<Length> = none;", "a"), "Option<Length>")
        self.assertEqual(typ('const a: Result<Length, Text> = err("too far");', "a"), "Result<Length, Text>")
        self.assertEqual(typ("const a = if true { some(1 m) } else { none };", "a"), "Option<Length>")
        self.assertEqual(typ('const a = if true { ok(1 m) } else { err("no") };', "a"), "Result<Length, Text>")

    def test_declared_types_are_checked(self):
        self.assertEqual(codes(wrap("const a: Option<Length> = some(3 s);")), ["TYPE_UNIT_MISMATCH"])
        self.assertEqual(codes(wrap("const a: Option<Length> = 3 mm;")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap("const a: Result<Length> = ok(1 m);")), ["TYPE_INVALID"])

    def test_function_boundaries(self):
        src = ("fn first(xs: Array<Length>, n: Int) -> Option<Length> = if n > 0 { some(xs[0]) } else { none };\n"
               "fn or_zero(x: Option<Length>) -> Length = match x { some(v) => v, none => 0 mm };\n"
               "export const a = or_zero(first([5 mm], 1));\nexport const b = or_zero(first([5 mm], 0));\n"
               "export const c = or_zero(none);")
        v = values(wrap(src))
        self.assertAlmostEqual(v["a"].n, 0.005)
        self.assertEqual([v["b"].n, v["c"].n], [0, 0])

    def test_cannot_compare_with_equals(self):
        r = check_text(wrap("const a = some(1 m);\nconst b = a == a;"))
        self.assertEqual(r.diags.codes(), ["TYPE_MISMATCH"])
        self.assertIn("match", r.diags.items[0].message)


class Match(unittest.TestCase):
    def test_option_result_and_enum(self):
        src = (MODE + "const o = some(4 mm);\nconst r: Result<Length, Text> = err(\"stale\");\n"
               "export const a = match o { some(x) => x * 2, none => 0 mm };\n"
               "export const b = match r { ok(x) => x, err(why) => 1 mm };\n"
               "export const c = match Mode.track { Mode.hold => 1, Mode.track => 2, Mode.stop => 3 };\n"
               "export const d = match Mode.stop { Mode.hold => 1, _ => 9 };")
        v = values(wrap(src))
        self.assertAlmostEqual(v["a"].n, 0.008)
        self.assertAlmostEqual(v["b"].n, 0.001)
        self.assertEqual([v["c"].n, v["d"].n], [2, 9])

    def test_values_print(self):
        v = values(wrap('export const a = some(4 mm);\nexport const b: Option<Length> = none;\n'
                        'export const c: Result<Length, Text> = err("too far");'))
        self.assertEqual([fmt_value(v[k]) for k in "abc"], ["some(4 mm)", "none", "err('too far')"])
        self.assertIsInstance(v["a"], OptVal)
        self.assertIsInstance(v["c"], ResVal)

    def test_arms_join_int_and_scalar(self):
        self.assertEqual(typ("const o = some(1);\nconst a = match o { some(x) => x, none => 0.5 };", "a"), "Scalar")

    def test_not_exhaustive_lists_missing_cases(self):
        r = check_text(wrap(MODE + "const a = match Mode.hold { Mode.hold => 1 };"))
        self.assertEqual(r.diags.codes(), ["MATCH_NOT_EXHAUSTIVE"])
        self.assertIn("Mode.track, Mode.stop", r.diags.items[0].message)
        r = check_text(wrap("const o = some(1 m);\nconst a = match o { some(x) => x };"))
        self.assertEqual(r.diags.codes(), ["MATCH_NOT_EXHAUSTIVE"])
        self.assertIn("none", r.diags.items[0].message)

    def test_unreachable_arms(self):
        self.assertEqual(codes(wrap(MODE + "const a = match Mode.hold { _ => 1, Mode.hold => 2 };")),
                         ["MATCH_ARM_UNREACHABLE"])
        self.assertEqual(codes(wrap(MODE + "const a = match Mode.hold { Mode.hold => 1, Mode.hold => 2, _ => 3 };")),
                         ["MATCH_ARM_UNREACHABLE"])
        self.assertEqual(codes(wrap("const o = some(1);\nconst a = match o { some(x) => x, none => 0, _ => 1 };")),
                         ["MATCH_ARM_UNREACHABLE"])

    def test_wrong_patterns_and_subjects(self):
        r = check_text(wrap('const r: Result<Length, Text> = ok(1 m);\nconst a = match r { some(x) => x, _ => 0 m };'))
        self.assertEqual(r.diags.codes(), ["TYPE_MISMATCH"])
        self.assertIn("ok, err", r.diags.items[0].help)
        self.assertEqual(codes(wrap("const a = match 3 mm { _ => 1 };")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(wrap(MODE + "enum Side { left, right }\n"
                                    "const a = match Mode.hold { Side.left => 1, _ => 2 };")), ["TYPE_MISMATCH"])

    def test_unknown_inner_type(self):
        self.assertEqual(codes(wrap("const o = none;\nconst a = match o { some(x) => x, none => 1 };")),
                         ["TYPE_INVALID"])

    def test_bound_name_is_scoped_to_its_arm(self):
        self.assertEqual(codes(wrap("const o = some(1 m);\nconst a = match o { some(x) => x, none => x };")),
                         ["NAME_UNDEFINED"])
        self.assertEqual(codes(wrap("fn f(x: Length) -> Length = match some(x) { some(x) => x, none => x };")),
                         ["DUPLICATE_DECLARATION"])

    def test_nested_patterns_now_nest(self):  # roadmap item 170: once a syntax error, now a pattern
        r = check_text(wrap(MODE + "const r: Result<Length, Mode> = ok(1 m);\n"
                            "const a = match r { err(Mode.hold) => 1 m, _ => 2 m };"))
        self.assertEqual(r.diags.codes(), [])


ROBOT = """
frame base;
@mechanics module m {
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute(name: "shoulder", axis: "y", offset: [0 mm, 0 mm, 50 mm], lower: -120 deg, upper: 120 deg),
        mech.revolute(name: "elbow", axis: "y", offset: [0 mm, 0 mm, 200 mm], lower: -150 deg, upper: 150 deg)
    ], tool: [0 mm, 0 mm, 150 mm]);
    export const near = mech.try_ik(arm, point(200 mm, 0 mm, 200 mm, frame: base));
    export const far = mech.try_ik(arm, point(900 mm, 0 mm, 0 mm, frame: base));
    export const shoulder = match near { ok(q) => q[0], err(why) => 0 deg };
    export const fallback = match far { ok(q) => q[0], err(why) => -1 deg };
}
"""


class TryIk(unittest.TestCase):
    def test_try_ik_returns_a_result(self):
        r = check_text(wrap(ROBOT))
        self.assertEqual(r.diags.codes(), [])
        v = {s.qualified: x for s, x in evaluate(r).values}
        self.assertTrue(v["m.near"].ok)
        self.assertFalse(v["m.far"].ok)
        self.assertIn("IK_UNREACHABLE", v["m.far"].value)
        self.assertAlmostEqual(v["m.fallback"].n, -0.017453292519943295)
        self.assertEqual(str(next(s for s in r.checker.symbols if s.qualified == "m.near").type),
                         "Result<JointAngles<base>(shoulder, elbow), Text>")

    def test_call_mistakes_still_stop_the_build(self):
        src = ROBOT.replace("mech.try_ik(arm, point(200 mm, 0 mm, 200 mm, frame: base))",
                            "mech.try_ik(arm, point(200 mm, 0 mm, 200 mm, frame: base), "
                            "axis: direction(1, 0, 0, frame: base), orientation: rot_z(0 deg))")
        r = check_text(wrap(src))
        evaluate(r)
        self.assertIn("MOTION_INVALID", r.diags.codes())


if __name__ == "__main__":
    unittest.main()
