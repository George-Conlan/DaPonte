"""Quantities measured along a direction (roadmap item 192a): `Length<up>`, `LinearSpeed<down>` ...

A height measured up-positive and a velocity measured down-positive (NED) are both plain numbers in most code, and
mixing them gives a sign error no unit check sees (benchmarks/field/f04, ArduPilot PR 20286). Declared with their
directions they cannot be added, compared or passed for each other until one is turned with a minus sign.
"""
import unittest

from helpers import check_text, codes, values, wrap


def messages(src: str) -> list[str]:
    return [d.message for d in check_text(src).diags]


class Directions(unittest.TestCase):
    def test_opposite_ways_cannot_be_combined(self):
        src = wrap("const h: Length<up> = 12 m;\nconst v: LinearSpeed<down> = 2 [m/s];\nexport const x = h - v * 3 s;")
        self.assertEqual(codes(src), ["TYPE_KIND_MISMATCH"])
        self.assertIn("one is measured up-positive and the other down-positive", messages(src)[0])
        self.assertIn("negate one: -x turns a down value into up", messages(src)[0])

    def test_different_axes_cannot_be_combined(self):
        src = wrap("const n: Length<north> = 5 m;\nconst h: Length<up> = 2 m;\nexport const x = n + h;")
        self.assertEqual(codes(src), ["TYPE_KIND_MISMATCH"])
        self.assertIn("measured along different directions (north and up)", messages(src)[0])

    def test_comparisons_are_checked_too(self):
        src = wrap("const h: Length<up> = 12 m;\nconst d: Length<down> = 2 m;\nexport const x = h > d;")
        self.assertEqual(codes(src), ["TYPE_KIND_MISMATCH"])

    def test_one_way_cannot_be_given_for_the_other(self):
        src = wrap("const d: Length<down> = 2 m;\nexport const h: Length<up> = d;")
        self.assertEqual(codes(src), ["TYPE_KIND_MISMATCH"])
        src = wrap("fn climb(h: Length<up>) -> Length<up> = h + 1 m;\nconst d: Length<down> = 2 m;\nexport const x = climb(d);")
        self.assertEqual(codes(src), ["TYPE_KIND_MISMATCH"])

    def test_negation_turns_a_value_round(self):
        v = values(wrap("const v: LinearSpeed<down> = 2 [m/s];\nexport const up: LinearSpeed<up> = -v;\n"
                        "export const h: Length<up> = 12 m + up * 3 s;"))
        self.assertAlmostEqual(v["h"].n, 6.0)
        self.assertAlmostEqual(v["up"].n, -2.0)

    def test_a_direction_survives_products_with_undirected_quantities(self):
        self.assertEqual(codes(wrap("const v: LinearSpeed<down> = 2 [m/s];\nexport const d: Length<down> = v * 3 s;\n"
                                    "export const r: LinearSpeed<down> = d / 3 s;")), [])
        # and the product keeps it, so it still cannot meet the other way
        self.assertEqual(codes(wrap("const v: LinearSpeed<down> = 2 [m/s];\nexport const d: Length<up> = v * 3 s;")),
                         ["TYPE_KIND_MISMATCH"])

    def test_two_directed_values_multiply_to_an_undirected_one(self):
        self.assertEqual(codes(wrap("const a: Length<down> = 2 m;\nconst b: Length<down> = 3 m;\nexport const r = a / b + 1;")), [])

    def test_abs_gives_a_size_with_no_direction(self):
        self.assertEqual(codes(wrap("const d: Length<down> = 2 m;\nconst h: Length<up> = 1 m;\nexport const x = abs(d) + h;")), [])

    def test_plain_values_join_either_way(self):
        v = values(wrap("const h: Length<up> = 12 m;\nexport const x: Length<up> = h + 1 m;\nexport const low = h < 0 m;"))
        self.assertAlmostEqual(v["x"].n, 13.0)

    def test_only_plain_quantities_take_a_direction(self):
        self.assertEqual(codes(wrap("export const x: Scalar<up> = 2;")), ["TYPE_INVALID"])
        self.assertEqual(codes(wrap("export const x: Angle<up> = 2 deg;")), ["TYPE_INVALID"])
        src = wrap("export const x: Length<sideways> = 2 m;")
        self.assertEqual(codes(src), ["TYPE_INVALID"])
        self.assertIn("one of up, down, north, south, east, west, forward, backward, left, right", messages(src)[0])

    def test_the_type_is_named_with_its_direction(self):
        src = wrap("const v: LinearSpeed<down> = 2 [m/s];\nexport const x: Length = v;")
        self.assertIn("LinearSpeed<down>", " ".join(messages(src)))


if __name__ == "__main__":
    unittest.main()
