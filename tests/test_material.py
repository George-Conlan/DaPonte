"""std.material (roadmap item 38; spec 7.5, 9.2): a built-in table with catalog provenance,
described and measured materials, assignment to parts, and mass. Skipped without CadQuery."""

import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import provenance, std_cad
from daponte.std_material import TABLE


def cad(body: str) -> str:
    return wrap("export @cad module parts {\nimport std.cad as cad;\nimport std.material as mat;\n" + body + "\n}")


BAR = "const box = cad.box(size: [100 mm, 20 mm, 10 mm]);\n"


def codes(src: str) -> list[str]:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


@unittest.skipUnless(std_cad.available(), "@cad needs CadQuery")
class Static(unittest.TestCase):
    """Checks that run before any geometry is built."""

    def test_unknown_material_suggests_a_name(self):
        r = check_text(cad("const m = mat.named(\"6061\");"))
        self.assertEqual(r.diags.codes(), ["MATERIAL_UNKNOWN"])
        self.assertEqual(r.diags.items[0].help, "did you mean '6061-t6'?")
        self.assertIn("pla", r.diags.items[0].notes[0])

    def test_missing_property(self):
        r = check_text(cad("const m = mat.material(name: \"foam\", density: 0.03 [g/cm^3]);\n"
                           "const s = mat.strength(m);"))
        self.assertEqual(r.diags.codes(), ["MATERIAL_PROPERTY_MISSING"])

    def test_density_must_be_a_density(self):
        self.assertEqual(check_text(cad("const m = mat.material(name: \"x\", density: 3 kg);")).diags.codes(),
                         ["TYPE_UNIT_MISMATCH"])

    def test_table_values_are_sane(self):
        for name, (rho, band, e, y, _) in TABLE.items():
            self.assertTrue(0.5 < rho < 20 and 0 < band < rho / 10 and 0 < e < 300 and 0 < y < 2000, name)


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Mass(unittest.TestCase):
    def test_mass_from_the_table_keeps_tolerance_and_provenance(self):
        src = cad(BAR + "export const bar = mat.assign(box, mat.named(\"6061-t6\"));\n"
                        "export const m = mat.mass(bar);")
        r = check_text(src)
        ev = evaluate(r)
        v = {s.qualified: x for s, x in ev.values}
        self.assertAlmostEqual(v["parts.m"].n, 100 * 20 * 10 * 2.70e-6, places=6)
        self.assertTrue(v["parts.m"].c)  # the table's density band carries through
        sym = next(s for s in r.checker.symbols if s.qualified == "parts.m")
        kinds = [(s.kind, s.label) for s in provenance.sources_of(r.checker, sym)]
        self.assertIn(("catalog", "Da Ponte material table (typical): 6061-t6"), kinds)

    def test_material_survives_later_edits(self):
        v = values(cad(BAR + "const bar = mat.assign(box, mat.named(\"pla\"));\n"
                             "const holed = cad.hole(bar, x: 0 mm, y: 0 mm, diameter: 8 mm, name: \"bore\");\n"
                             "export const m = mat.mass(cad.translate(holed, x: 5 mm));"))
        import math
        self.assertAlmostEqual(v["parts.m"].n, (20000 - math.pi * 16 * 10) * 1.24e-6, places=6)

    def test_measured_material(self):
        src = cad(BAR + "const pla = mat.material(name: \"garage PLA\", "
                        "density: measured(1.21 [g/cm^3] ± 0.02 [g/cm^3], source: \"scale\"));\n"
                        "export const m = mat.mass(mat.assign(box, pla));")
        r = check_text(src)
        ev = evaluate(r)
        m = dict((s.qualified, x) for s, x in ev.values)["parts.m"]
        self.assertAlmostEqual(m.n, 20000 * 1.21e-6, places=6)
        sym = next(s for s in r.checker.symbols if s.qualified == "parts.m")
        self.assertIn("measured", [s.kind for s in provenance.sources_of(r.checker, sym)])

    def test_mass_needs_a_material(self):
        r = check_text(cad(BAR + "const m = mat.mass(box);"))
        self.assertEqual(r.diags.codes(), ["MATERIAL_MISSING"])

    def test_union_of_different_materials_has_none(self):
        r = check_text(cad(BAR + "const a = mat.assign(box, mat.named(\"pla\"));\n"
                                 "const b = mat.assign(cad.translate(box, z: 10 mm), mat.named(\"petg\"));\n"
                                 "const m = mat.mass(cad.union(a, b));"))
        self.assertEqual(r.diags.codes(), ["MATERIAL_MISSING"])

    def test_union_of_one_material_keeps_it(self):
        v = values(cad(BAR + "const pla = mat.named(\"pla\");\nconst a = mat.assign(box, pla);\n"
                             "const b = mat.assign(cad.translate(box, z: 10 mm), pla);\n"
                             "export const m = mat.mass(cad.union(a, b));"))
        self.assertAlmostEqual(v["parts.m"].n, 40000 * 1.24e-6, places=6)


if __name__ == "__main__":
    unittest.main()
