"""A board from its schematic (roadmap item 173b): KiCad's real footprints, the schematic's nets, tracks from pad to
pad. Checked by KiCad's DRC with --schematic-parity (the board must be the schematic), a board deliberately wired
wrong must fail it, and every real pad must land in the Gerber exactly where Da Ponte put it."""

import re
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap

from daponte import kicad_lib as K
from daponte import std_board as B
from daponte.pcb_refresh import kicad_cli

HAVE_KICAD = kicad_cli() is not None and K.kicad_share() is not None
EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "schematics.dp"


def board_values(edit=None):
    text = EXAMPLE.read_text(encoding="utf-8")
    if edit:
        o, n = edit
        assert text.count(o) == 1, o
        text = text.replace(o, n)
    return values(text)


def codes(edit):
    text = EXAMPLE.read_text(encoding="utf-8")
    o, n = edit
    assert text.count(o) == 1, o
    r = check_text(text.replace(o, n))
    if r.ok:
        evaluate(r)
    return r.diags.codes()


@unittest.skipUnless(HAVE_KICAD, "needs KiCad and its libraries")
class FromTheSchematic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = board_values()
        cls.b = cls.v["power.pcb"]

    def test_daponte_and_kicad_agree_it_is_right(self):
        self.assertEqual(self.v["power.pcb_rules"].status, "pass", self.v["power.pcb_rules"].message)
        r = self.v["power.pcb_kicad"]
        self.assertEqual(r.status, "pass", r.message)
        self.assertIn("0 errors, 0 unconnected, 0 warnings", r.message)

    def test_parity_catches_a_board_wired_differently(self):
        orig = B.kicad_names

        def swapped(b):
            names = orig(b)
            pads = dict(names["pads"])
            pads[("R1", "1")], pads[("R1", "2")] = pads[("R1", "2")], pads[("R1", "1")]  # R1 turned round
            return {"pads": pads, "nets": names["nets"]}

        try:
            B.kicad_names = swapped
            st, lines = B.run_drc(self.b)
        finally:
            B.kicad_names = orig
        self.assertEqual(st, "fail")
        self.assertIn("schematic parity", "\n".join(lines))

    def test_real_pads_land_where_daponte_puts_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = B.build(self.b, Path(tmp) / "b")
            text = (Path(tmp) / "b" / "gerbers" / "power_board-F_Cu.gbr").read_text(encoding="utf-8")
            self.assertTrue(any(f.suffix == ".zip" for f in files))
            self.assertTrue((Path(tmp) / "b" / "power_board.kicad_sch").is_file())
        flashes = sorted((round(int(x) / 1e6, 3), round(int(y) / 1e6, 3))
                         for x, y in re.findall(r"^X(-?\d+)Y(-?\d+)D03\*$", text, re.M))
        mine = sorted({(round(x * 1000, 3), round(y * 1000, 3)) for pl in self.b.parts for p in pl.fp.pads
                       for x, y in [pl.to_board(p.x, p.y)]} | {(round(v.x * 1000, 3), round(v.y * 1000, 3))
                                                                for v in self.b.vias})
        for pt in mine:  # every pad and via, including the rotated connector and the SOIC, is flashed there
            self.assertTrue(any(abs(pt[0] - f[0]) < 0.002 and abs(pt[1] - f[1]) < 0.002 for f in flashes), pt)

    def test_pads_of_one_number_follow_the_footprint(self):
        # the SOT-223's tab and pin 2 are both pad 2, and its footprint does not join them inside: without the
        # link, Da Ponte and KiCad both say +3V3 is not routed
        v = board_values(('                brd.track("+3V3", points: [[16.85 mm, 20 mm], [23.15 mm, 20 mm]], '
                          'width: 0.8 mm),\n', ""))
        self.assertIn("+3V3 is not routed", v["power.pcb_rules"].message)
        self.assertIn("1 unconnected", v["power.pcb_kicad"].message)


@unittest.skipUnless(HAVE_KICAD, "needs KiCad and its libraries")
class Refusals(unittest.TestCase):
    def test_codes(self):
        self.assertIn("BOARD_INVALID", codes(('brd.at("D1", [46 mm, 10 mm]),', "")))       # D1 not placed
        self.assertIn("BOARD_INVALID", codes(('brd.at("D1", [46 mm, 10 mm]),',
                                              'brd.at("D1", [46 mm, 10 mm]), brd.at("D9", [1 mm, 1 mm]),')))
        self.assertIn("BOARD_INVALID", codes(('export const pcb = brd.board(name: "power_board"',
                                              'export const pcb = brd.board(name: "other"')))
        self.assertIn("BOARD_INVALID", codes(('brd.track("BUF", from: "U2.1", to: "U2.2"',
                                              'brd.track("BUF", from: "U2.1", to: "U2.3"')))    # U2.3 is SENSE
        self.assertIn("BOARD_INVALID", codes(('brd.track("BUF", from: "U2.1", to: "U2.2"',
                                              'brd.track("BUF", from: "U2.1", to: "U2.9"')))    # no pad 9


if __name__ == "__main__":
    unittest.main()
