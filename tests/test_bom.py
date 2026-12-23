"""std.bom (a bill of materials from the design) and t.pending (a bench test not yet run is unknown), roadmap
item 138."""

import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import std_cad

BOM = """module shop {
    import std.bom as bom;
    export const servo_price = 15;
    export const parts = bom.list(name: "rig", items: [
        bom.item("servo", count: 3, each: servo_price, source: "selection"),
        bom.item("bearing, \\"608\\"", count: 8, each: 0.5),
        bom.item("screws, nuts", count: 1, each: 6, note: "M3")]);
    export const total = parts.total;
    export const lines = parts.lines;
}"""


def codes(src: str) -> list[str]:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Bom(unittest.TestCase):
    def test_total_and_lines(self):
        v = values(wrap(BOM))
        self.assertAlmostEqual(v["shop.total"].n, 3 * 15 + 8 * 0.5 + 6)
        self.assertEqual(v["shop.lines"].n, 3)

    def test_csv_and_markdown(self):
        bom = values(wrap(BOM))["shop.parts"]
        csv = bom.csv().splitlines()
        self.assertEqual(csv[0], "kind,count,item,each,cost,source,note,driver")
        self.assertIn('buy,8,"bearing, ""608""",0.50,4.00,,,', csv)  # commas and quotes are escaped
        self.assertEqual(csv[-1], "total,,,,55.00,,,")
        md = bom.markdown()
        self.assertIn("## To buy", md)
        self.assertIn("**Total: 55.00**", md)

    def test_a_line_listed_twice(self):
        self.assertIn("BOM_INVALID", codes(wrap(BOM.replace('"screws, nuts"', '"servo"'))))

    def test_a_count_of_zero(self):
        self.assertIn("BOM_INVALID", codes(wrap(BOM.replace("count: 1, each: 6", "count: 0, each: 6"))))

    def test_items_must_be_bom_items(self):
        self.assertIn("TYPE_MISMATCH", codes(wrap('import std.bom as bom;\nexport const b = bom.list(name: "x", '
                                                  'items: [1, 2]);')))


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Printed(unittest.TestCase):
    SRC = """export @cad module parts {
    import std.cad as cad;
    import std.material as mat;
    export const block = mat.assign(cad.extrude(cad.rect(100 mm, 50 mm), 10 mm), mat.named("petg"));
}
export @fabricate(process: print3d) module prints {
    import std.print3d as p3;
    const printer = p3.printer(name: "bench", bed: [250 mm, 210 mm, 220 mm]);
    export const job = p3.job(part: parts.block, printer: printer, settings: p3.settings(material: "PETG"));
}
module shop {
    import std.bom as bom;
    export const parts_list = bom.list(name: "prints", items: [bom.printed("block", job: prints.job, count: 2)]);
}"""

    def test_priced_by_solid_mass(self):
        b = values(wrap(self.SRC))["shop.parts_list"]
        grams = 100 * 50 * 10 * 1.27 / 1000  # 63.5 g of PETG
        self.assertAlmostEqual(b.items[0].each, grams / 1000 * 25, places=6)
        self.assertEqual(b.items[0].kind, "print")
        self.assertRegex(b.items[0].source, r"^PETG, 6[34] g solid each$")


class Drivable(unittest.TestCase):
    """bom.drivable (roadmap item 139): does every part run on code Da Ponte generates?"""

    def status(self, servo_driver: str, screws: str = ', driver: "none"') -> str:
        src = wrap('module shop {\n    import std.bom as bom;\n'
                   '    export const parts = bom.list(name: "rig", items: [\n'
                   f'        bom.item("servo", count: 3, each: 15{servo_driver}),\n'
                   '        bom.item("board", count: 1, each: 15, driver: "esp32-s3-devkitc-1"),\n'
                   f'        bom.item("screws", count: 1, each: 6{screws})]);\n'
                   '    export const in_daponte = bom.drivable(parts);\n}')
        return values(src)["shop.in_daponte"].status

    def test_every_part_has_a_driver_here(self):
        self.assertEqual(self.status(', driver: "feetech_sts"'), "pass")

    def test_a_part_with_no_driver_in_this_build(self):
        self.assertEqual(self.status(', driver: "dynamixel_2"'), "fail")

    def test_a_line_that_says_nothing_is_unknown(self):
        self.assertEqual(self.status(', driver: "pwm_servo"', screws=""), "unknown")


class Pending(unittest.TestCase):
    SRC = """export @test module bench {
    import std.test as t;
    export const stall: Option<Current> = MEASURED;
    export const fits = match stall { some(i) => t.at_most(i, 3 A), none => t.pending("stall current at 6 V") };
}"""

    def test_not_measured_is_unknown(self):
        r = values(wrap(self.SRC.replace("MEASURED", "none")))["bench.fits"]
        self.assertEqual(r.status, "unknown")
        self.assertEqual(r.message, "not measured yet: stall current at 6 V")

    def test_a_measurement_decides_it(self):
        ok = values(wrap(self.SRC.replace("MEASURED", 'some(measured(2.6 A, source: "bench PSU"))')))["bench.fits"]
        bad = values(wrap(self.SRC.replace("MEASURED", 'some(measured(3.4 A, source: "bench PSU"))')))["bench.fits"]
        self.assertEqual((ok.status, bad.status), ("pass", "fail"))


if __name__ == "__main__":
    unittest.main()
