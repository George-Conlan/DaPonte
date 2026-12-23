"""Item 192b: an Angle multiplied by 180/pi or pi/180 written out is reported (ANGLE_CONVERTED_BY_HAND)."""
import unittest

from daponte.driver import check_text

CODE = "ANGLE_CONVERTED_BY_HAND"


def codes(body: str) -> list[str]:
    src = "module t {\n    const x = 0.5;\n    const y = 0.2;\n    const a: Angle = 30 deg;\n" + body + "\n}\n"
    return check_text(src, "t.dp").diags.codes()


class AngleByHand(unittest.TestCase):
    def test_hand_conversions_are_reported(self):
        for body in ("export const b: Angle = atan(y / x) * 180 / 3.141592653589793;",
                     "export const b: Angle = atan(y / x) * 180.0 / 3.14159;",
                     "export const b: Angle = a * 57.2958;",
                     "export const b: Angle = a * 57.3;",
                     "export const b: Angle = 57.29578 * a;",
                     "export const b: Angle = a * (180 / 3.1416);",
                     "export const b: Angle = a * 3.141592653589793 / 180;",
                     "export const b: Angle = a / 57.2958;",
                     "export const b: Angle = a * 0.0174533;",
                     "export const w: AngularVelocity = 2 [rad/s] * 57.2958;"):
            with self.subTest(body=body):
                self.assertEqual(codes(body).count(CODE), 1)

    def test_ordinary_arithmetic_is_not(self):
        for body in ("export const b: Angle = a * 2;",
                     "export const b: Angle = a * 180;",
                     "export const b: Angle = a / 3.141592653589793;",
                     "export const b: Angle = a * 2 * 3.141592653589793;",
                     "export const n = a / 1 deg;",
                     "export const s = x * 180 / 3.141592653589793;",
                     "export const b: Angle = (x * 180 / 3.141592653589793) * 1 deg;",
                     "export const b: Angle = a * 60 / 3600;"):
            with self.subTest(body=body):
                self.assertNotIn(CODE, codes(body))

    def test_it_is_a_warning(self):
        r = check_text("module t {\n    export const b: Angle = 1 rad * 57.2958;\n}\n", "t.dp")
        self.assertTrue(r.ok)
        self.assertIn(CODE, r.diags.codes())


if __name__ == "__main__":
    unittest.main()
