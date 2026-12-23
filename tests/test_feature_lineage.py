"""Feature lineage across edits (spec 7.3; P04/P05 in 18.3): the edit-sequence suite.

Each test applies one kind of edit to a part with named features and checks the contract:
a feature that survives keeps its name and gets updated coordinates (P04); a feature that is
deleted, renamed, removed by geometry, or split is diagnosed, and no nearby face is ever
substituted (P05). Skipped without CadQuery.
"""

import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import std_cad

BASE = """const plate = cad.extrude(cad.rect({length}, 40 mm), 8 mm);
const bored = cad.hole(plate, x: {bore_x}, y: 0 mm, diameter: 8 mm, name: "bore");
"""


def cad(body: str, length: str = "120 mm", bore_x: str = "30 mm") -> str:
    return wrap("@cad module parts {\nimport std.cad as cad;\n" + BASE.format(length=length, bore_x=bore_x)
                + body + "\n}")


def codes(src: str) -> list[str]:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Survives(unittest.TestCase):
    """P04: geometry changes, the named bore stays semantically intact, references follow it."""

    def test_P04_longer_plate(self):
        for length in ("120 mm", "160 mm", "90 mm"):
            v = values(cad("export const x = bored.features.bore.x;", length=length))
            self.assertAlmostEqual(v["parts.x"].n, 0.030)

    def test_P04_moved_bore_updates_dependents(self):
        v = values(cad("export const x = bored.features.bore.x;\n"
                       "export const c = cad.chamfer(bored, edges: bored.features.bore, size: 0.5 mm);",
                       bore_x="-20 mm"))
        self.assertAlmostEqual(v["parts.x"].n, -0.020)

    def test_P04_translated_part_moves_the_bore(self):
        v = values(cad("const m = cad.translate(bored, x: 5 mm, y: 2 mm);\n"
                       "export const c = cad.chamfer(m, edges: m.features.bore, size: 0.5 mm);\n"
                       "export const y = c.features.bore.y;"))
        self.assertAlmostEqual(v["parts.y"].n, 0.002)

    def test_P04_unrelated_cut_leaves_the_bore(self):
        v = values(cad("export const p = cad.pocket(bored, cad.rect(20 mm, 20 mm, x: -30 mm), name: \"tray\", depth: 3 mm);\n"
                       "export const d = p.features.bore.diameter;"))
        self.assertAlmostEqual(v["parts.d"].n, 0.008)

    def test_P04_partly_cut_bore_is_still_the_bore(self):
        # a slot nicks the bore wall: the bore keeps one connected surface, so it keeps its meaning
        v = values(cad("export const s = cad.slot(bored, x: 30 mm, y: 8 mm, length: 20 mm, width: 4 mm, name: \"nick\");\n"
                       "export const x = s.features.bore.x;"))
        self.assertAlmostEqual(v["parts.x"].n, 0.030)

    def test_P04_rounding_the_bore_edges_keeps_it(self):
        v = values(cad("export const f = cad.fillet(bored, edges: \"top\", radius: 1 mm);\n"
                       "export const g = cad.chamfer(f, edges: f.features.bore, size: 0.3 mm);"))
        self.assertIn("bore", v["parts.g"].features)


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Invalidated(unittest.TestCase):
    """P05: an edit that removes, renames or splits a required feature fails where it is used."""

    def test_P05_feature_deleted_from_source(self):
        src = wrap("@cad module parts {\nimport std.cad as cad;\n"
                   "const plate = cad.extrude(cad.rect(120 mm, 40 mm), 8 mm);\n"
                   "export const x = plate.features.bore.x;\n}")
        r = check_text(src)
        self.assertEqual(r.diags.codes(), ["FEATURE_REFERENCE_INVALID"])
        self.assertIn("no replacement face is selected automatically", r.diags.items[0].notes[-1])

    def test_P05_feature_renamed(self):
        src = cad("export const x = bored.features.bore.x;").replace('name: "bore"', 'name: "bearing"')
        r = check_text(src)
        self.assertEqual(r.diags.codes(), ["FEATURE_REFERENCE_INVALID"])
        self.assertIn("bearing", r.diags.items[0].notes[0])

    def test_P05_cut_removes_the_bore(self):
        src = cad("const block = cad.translate(cad.box(size: [20 mm, 20 mm, 20 mm]), x: 30 mm);\n"
                  "export const c = cad.cut(bored, block);")
        self.assertEqual(codes(src), ["FEATURE_REMOVED"])

    def test_P05_union_fills_the_bore(self):
        src = cad("const plug = cad.translate(cad.cylinder(radius: 5 mm, height: 8 mm), x: 30 mm, z: 4 mm);\n"
                  "export const u = cad.union(bored, plug);")
        self.assertEqual(codes(src), ["FEATURE_REMOVED"])

    def test_P05_slot_through_the_bore_splits_it(self):
        src = cad("export const s = cad.slot(bored, x: 30 mm, y: 0 mm, length: 30 mm, width: 4 mm, name: \"cross\");")
        self.assertEqual(codes(src), ["FEATURE_SPLIT"])

    def test_P05_through_slot_splits_a_pocket_floor(self):
        src = cad("const p = cad.pocket(bored, cad.rect(30 mm, 20 mm, x: -30 mm), name: \"tray\", depth: 3 mm);\n"
                  "export const s = cad.slot(p, x: -30 mm, y: 0 mm, length: 40 mm, width: 4 mm, angle: 90 deg, "
                  "name: \"divider\");")
        self.assertEqual(codes(src), ["FEATURE_SPLIT"])

    def test_P05_failure_is_reported_where_the_edit_happens(self):
        src = cad("const block = cad.translate(cad.box(size: [20 mm, 20 mm, 20 mm]), x: 30 mm);\n"
                  "export const c = cad.cut(bored, block);")
        r = check_text(src)
        evaluate(r)
        d = r.diags.items[0]
        self.assertIn("removes feature 'bore'", d.message)
        self.assertIn("cad.cut", d.span.source.text[d.span.start:d.span.end])


if __name__ == "__main__":
    unittest.main()
