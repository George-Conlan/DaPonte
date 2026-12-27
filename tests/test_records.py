"""Records and enums (spec 5.1 core values, 5.5 grammar)."""

import unittest

from helpers import codes, values, wrap

from daponte import tolerance as tol
from daponte.evaluator import EnumVal, RecordVal

LINK = "record Link { length: Length; mass: Mass; }\n"


class Records(unittest.TestCase):
    def test_construct_and_access(self):
        v = values(wrap(LINK + "const l = Link(length: 180 mm, mass: 84 g);\nexport const len2 = l.length * 2;"))
        self.assertAlmostEqual(v["len2"].n, 0.36)
        self.assertIsInstance(v["l"], RecordVal)

    def test_field_order_free(self):
        v = values(wrap(LINK + "export const l = Link(mass: 84 g, length: 1 m);"))
        self.assertAlmostEqual(v["l"].fields["length"].n, 1.0)

    def test_wrong_field_units(self):
        self.assertEqual(codes(wrap(LINK + "const l = Link(length: 2 kg, mass: 84 g);")), ["TYPE_UNIT_MISMATCH"])

    def test_missing_field(self):
        self.assertEqual(codes(wrap(LINK + "const l = Link(length: 1 m);")), ["ARGUMENT_MISSING"])

    def test_unknown_field_suggests(self):
        src = wrap(LINK + "const l = Link(lenght: 1 m, mass: 1 kg);")
        self.assertEqual(codes(src), ["ARGUMENT_UNKNOWN"])

    def test_positional_field_rejected(self):
        self.assertEqual(codes(wrap(LINK + "const l = Link(1 m, 1 kg);")), ["ARGUMENT_UNNAMED", "ARGUMENT_UNNAMED"])

    def test_unknown_member(self):
        src = wrap(LINK + "const l = Link(length: 1 m, mass: 1 kg);\nconst x = l.width;")
        self.assertEqual(codes(src), ["MEMBER_UNDEFINED"])

    def test_record_as_parameter_and_return(self):
        src = wrap(
            LINK + "fn stretch(l: Link, by: Length) -> Link = Link(length: l.length + by, mass: l.mass);\n"
            "export const stretched = stretch(Link(length: 1 m, mass: 1 kg), 20 cm);"
        )
        self.assertAlmostEqual(values(src)["stretched"].fields["length"].n, 1.2)

    def test_a_record_named_like_a_domain_type(self):
        # Joint, Part and Branch are also built-in domain types; in the user's scope their record wins
        src = wrap("record Joint { name: Text; lower: Angle; }\n"
                   "fn low(j: Joint) -> Angle = j.lower;\n"
                   "export const x = low(Joint(name: \"elbow\", lower: -120 deg));")
        self.assertAlmostEqual(values(src)["x"].n, -2.0943951023931957)

    def test_declared_record_type(self):
        self.assertEqual(codes(wrap(LINK + "const l: Link = Link(length: 1 m, mass: 1 kg);")), [])
        other = "record Other { length: Length; }\n"
        self.assertEqual(
            codes(wrap(LINK + other + "const l: Link = Other(length: 1 m);")), ["TYPE_MISMATCH"]
        )

    def test_tolerance_flows_through_fields(self):
        src = wrap(LINK + "const l = Link(length: 180 mm ± 0.1 mm, mass: 84 g);\nexport const d = l.length * 2;")
        v = values(src)["d"]
        self.assertAlmostEqual(tol.analyze(v.n, v.c).wc_upper, 0.0002)

    def test_field_kind_from_declaration(self):
        src = wrap("record Servo { stall: Torque; }\nexport const servo = Servo(stall: 0.5 [N*m]);")
        self.assertEqual(values(src)["servo"].fields["stall"].kind, "torque")
        self.assertEqual(codes(wrap("record Servo { stall: Torque; }\nconst servo = Servo(stall: 2 J);")),
                         ["TYPE_KIND_MISMATCH"])

    def test_exported_record_from_other_module(self):
        src = wrap("export module parts {\n export record P { x: Length; }\n}\n"
                   "fn f(p: parts.P) -> Length = p.x;\nexport const y = f(parts.P(x: 3 m));")
        self.assertAlmostEqual(values(src)["y"].n, 3.0)

    def test_private_record_type(self):
        src = wrap("module parts {\n record P { x: Length; }\n}\nfn f(p: parts.P) -> Length = p.x;")
        self.assertEqual(codes(src), ["PRIVATE_SYMBOL"])

    def test_recursive_record(self):
        self.assertIn("RECORD_RECURSIVE", codes(wrap("record R { inner: R; }")))

    def test_records_compare_field_by_field(self):
        src = wrap(LINK + "const a = Link(length: 1 m, mass: 1 kg);\nconst same = a == Link(length: 100 cm, mass: 1 kg);\n"
                   "const other = a == Link(length: 2 m, mass: 1 kg);")
        self.assertEqual(codes(src), [])
        self.assertIs(values(src)["same"], True)
        self.assertIs(values(src)["other"], False)

    def test_records_have_no_order(self):
        src = wrap(LINK + "const a = Link(length: 1 m, mass: 1 kg);\nconst b = a < a;")
        self.assertEqual(codes(src), ["TYPE_MISMATCH"])

    def test_nested_records(self):
        src = wrap(LINK + "record Arm { upper: Link; fore: Link; }\n"
                   "const a = Arm(upper: Link(length: 1 m, mass: 1 kg), fore: Link(length: 2 m, mass: 1 kg));\n"
                   "export const reach = a.upper.length + a.fore.length;")
        self.assertAlmostEqual(values(src)["reach"].n, 3.0)


class Enums(unittest.TestCase):
    MODE = "enum Mode { hold, track, }\n"

    def test_variant_value_and_equality(self):
        v = values(wrap(self.MODE + "export const mode = Mode.track;\nexport const is_hold = mode == Mode.hold;"))
        self.assertEqual(v["mode"], EnumVal(v["mode"].decl, "track"))
        self.assertIs(v["is_hold"], False)

    def test_unknown_variant(self):
        self.assertEqual(codes(wrap(self.MODE + "const mode = Mode.trak;")), ["MEMBER_UNDEFINED"])

    def test_different_enums_not_comparable(self):
        src = wrap(self.MODE + "enum Other { hold }\nconst x = Mode.hold == Other.hold;")
        self.assertEqual(codes(src), ["TYPE_MISMATCH"])

    def test_enum_field(self):
        src = wrap(self.MODE + "record Joint { mode: Mode; }\nexport const j = Joint(mode: Mode.hold);"
                   "\nexport const holding = j.mode == Mode.hold;")
        self.assertIs(values(src)["holding"], True)

    def test_enum_field_wrong_enum(self):
        src = wrap(self.MODE + "enum Other { hold }\nrecord Joint { mode: Mode; }\nconst j = Joint(mode: Other.hold);")
        self.assertEqual(codes(src), ["TYPE_MISMATCH"])

    def test_duplicate_variant(self):
        self.assertEqual(codes(wrap("enum E { a, a }")), ["DUPLICATE_DECLARATION"])


AXIS = """record Axis {
    kind: Text; lead: Length;
    /// Travel per motor turn.
    fn per_turn(self) -> Length = self.lead;
    /// A belt has no critical speed: only a ball screw whirls.
    fn critical_speed(self) -> AngularVelocity {
        require(self.kind == "screw", "a belt has no critical speed", code: "GANTRY_UNKNOWN");
        return 3000 rpm * (self.lead / 5 mm);
    }
}
const screw = Axis(kind: "screw", lead: 10 mm);
const belt = Axis(kind: "belt", lead: 40 mm);
"""


class ComputedMembers(unittest.TestCase):
    """`fn name(self) -> T` in a record: a value read like a field, worked out when read, which may refuse."""

    def test_read_like_fields(self):
        v = values(wrap(AXIS + "export const a = screw.critical_speed;\nexport const b = belt.per_turn * 2;"))
        self.assertAlmostEqual(v["a"].n, 6000 * 2 * 3.141592653589793 / 60)
        self.assertAlmostEqual(v["b"].n, 0.08)

    def test_one_that_refuses_only_when_read(self):
        from helpers import check_text, evaluate

        r = check_text(wrap(AXIS + "export const ok = belt.per_turn;"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), [])  # a belt is fine until its critical speed is asked for
        r = check_text(wrap(AXIS + "export const c = belt.critical_speed;"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["GANTRY_UNKNOWN"])

    def test_mistakes(self):
        self.assertEqual(codes(wrap(AXIS + "const c = screw.critcal_speed;")), ["MEMBER_UNDEFINED"])
        self.assertEqual(codes(wrap("record A { x: Length; fn x(self) -> Length = self.x; }")),
                         ["DUPLICATE_DECLARATION"])
        self.assertEqual(codes(wrap("record A { x: Length; fn y(self) -> Mass = self.x; }")), ["TYPE_UNIT_MISMATCH"])
        self.assertEqual(codes(wrap("record A { x: Length; fn y(me) -> Length = me.x; }")), ["SYNTAX_ERROR"])


if __name__ == "__main__":
    unittest.main()
