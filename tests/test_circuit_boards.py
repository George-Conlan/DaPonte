"""Circuit boards Da Ponte writes (roadmap item 164a). Checked three ways: the clearance geometry against closed forms;
Da Ponte's own rule check against KiCad's on the same boards (the same faults, the same distances); and the Gerber and
drill files KiCad writes read back independently, so every pad lands where Da Ponte put it and every hole is drilled."""

import math
import re
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap

from daponte import std_board as B
from daponte.electronics import width_for_current
from daponte.pcb_refresh import kicad_cli

MM = 1e-3
HAVE_KICAD = kicad_cli() is not None

GOOD = """
    fn servo(ref: Text, y: Length, signal: Text) -> Placement =
        brd.place(ref, brd.header(pins: 3), at: [38 mm, y], rotation: 90 deg, nets: [signal, "VBAT", "GND"]);
    export const board = brd.board(name: "servo_power",
        outline: [[0 mm, 0 mm], [50 mm, 0 mm], [50 mm, 35 mm], [0 mm, 35 mm]],
        nets: [brd.net("VBAT", current: 3 A), brd.net("GND", current: 3 A), brd.net("S1"), brd.net("S2"),
               brd.net("S3")],
        parts: [brd.place("J1", brd.terminal(pins: 2), at: [9 mm, 7 mm], rotation: 90 deg, nets: ["VBAT", "GND"]),
                brd.place("J5", brd.header(pins: 4), at: [8 mm, 30 mm], nets: ["S1", "S2", "S3", "GND"]),
                servo("J2", 28 mm, "S1"), servo("J3", 20 mm, "S2"), servo("J4", 12 mm, "S3"),
                brd.place("C1", brd.chip("0805"), at: [30 mm, 9.5 mm], nets: ["VBAT", "GND"])],
        tracks: [
            brd.track("VBAT", points: [[9 mm, 7 mm], [40.54 mm, 7 mm], [40.54 mm, 28 mm]], width: 1.5 mm),
            brd.track("VBAT", points: [[29.0875 mm, 9.5 mm], [29.0875 mm, 7 mm]], width: 0.5 mm, current: 0.5 A),
            brd.track("GND", layer: "bottom", width: 1.5 mm, points: [[9 mm, 12.08 mm], [16 mm, 12.08 mm],
                      [16 mm, 3 mm], [43.08 mm, 3 mm], [43.08 mm, 28 mm]]),
            brd.track("GND", layer: "bottom", width: 0.5 mm, current: 0.1 A,
                      points: [[8 mm, 22.38 mm], [12 mm, 22.38 mm], [12 mm, 12.08 mm]]),
            brd.track("GND", points: [[30.9125 mm, 9.5 mm], [32.5 mm, 9.5 mm]], width: 0.5 mm, current: 0.5 A),
            brd.track("GND", layer: "bottom", points: [[32.5 mm, 9.5 mm], [32.5 mm, 3 mm]], width: 0.5 mm,
                      current: 0.5 A),
            brd.track("S1", points: [[8 mm, 30 mm], [34 mm, 30 mm], [34 mm, 28 mm], [38 mm, 28 mm]], width: 0.3 mm),
            brd.track("S2", points: [[8 mm, 27.46 mm], [28 mm, 27.46 mm], [28 mm, 20 mm], [38 mm, 20 mm]],
                      width: 0.3 mm),
            brd.track("S3", points: [[8 mm, 24.92 mm], [22 mm, 24.92 mm], [22 mm, 12 mm], [38 mm, 12 mm]],
                      width: 0.3 mm)],
        vias: [brd.via("GND", at: [32.5 mm, 9.5 mm])],
        holes: [brd.hole(at: [3.5 mm, 3.5 mm], diameter: 3.2 mm), brd.hole(at: [46.5 mm, 3.5 mm], diameter: 3.2 mm),
                brd.hole(at: [46.5 mm, 31.5 mm], diameter: 3.2 mm), brd.hole(at: [3.5 mm, 31.5 mm], diameter: 3.2 mm)]);
    export const rules = brd.check(board);
"""


def src(body: str) -> str:
    return wrap("@electrical module m {\n    import std.board as brd;\n" + body + "\n}")


def board(body: str = GOOD, edits=()):
    for o, n in edits:
        assert body.count(o) == 1, o
        body = body.replace(o, n)
    return values(src(body))


def codes(text):
    r = check_text(text)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


def kicad_actual(status_lines: str) -> list:
    return [float(x) for x in re.findall(r"actual (\d+\.\d+) mm", status_lines)]


class FootprintAngles(unittest.TestCase):
    def test_an_unlocked_text_field_keeps_its_flag(self):
        # KiCad writes (at x y [angle] [unlocked]); Espressif's ESP32-S3-DevKitC footprint has (at x y unlocked)
        self.assertEqual(B._turned(["at", "1", "2", "unlocked"], 90), ["at", "1", "2", "90", "unlocked"])
        self.assertEqual(B._turned(["at", "1", "2", "45", "unlocked"], 90), ["at", "1", "2", "135", "unlocked"])
        self.assertEqual(B._turned(["at", "1", "2"], 0), ["at", "1", "2", "0"])
        self.assertEqual(B._turned(["at", "1", "2", "30"], 15), ["at", "1", "2", "45"])


class OlderFootprintFiles(unittest.TestCase):
    """KiCad 6 footprints (Espressif's ESP32-S3-DevKitC) name the part with (fp_text reference "REF**"): written into
    the board as they were, KiCad showed REF** for the part and its schematic parity check could not pair it."""

    def test_reference_and_value_texts_become_properties(self):
        from daponte import kicad_lib as K

        k = B._modern(["fp_text", "reference", K.Str("REF**"), ["at", "12.7", "-2.1"], ["layer", K.Str("F.SilkS")],
                       "hide", ["effects", ["font", ["size", "1", "1"]]], ["tstamp", "c8227f23"]])
        self.assertEqual(k[0], "property")
        self.assertEqual(str(k[1]), "Reference")
        self.assertIn(["hide", "yes"], k)
        self.assertNotIn("hide", k)
        self.assertIn(["uuid", "c8227f23"], k)
        self.assertEqual(str(B._modern(["fp_text", "value", K.Str("x")])[1]), "Value")

    def test_other_texts_stay_texts(self):
        from daponte import kicad_lib as K

        k = B._modern(["fp_text", "user", K.Str("GPIO4"), ["at", "1", "2", "unlocked"], ["tstamp", "ab"]])
        self.assertEqual(k[:2], ["fp_text", "user"])
        self.assertEqual(k[-1], ["uuid", "ab"])

    def test_mounting_holes_are_the_boards_alone(self):
        pcb = B.kicad_pcb(board()["m.board"])
        holes = pcb.split('(footprint "MountingHole_')[1:]
        self.assertEqual(len(holes), 4)
        for h in holes:
            self.assertIn("(attr exclude_from_pos_files exclude_from_bom board_only)", h.split(chr(10) + "  )")[0])


class Geometry(unittest.TestCase):
    def cu(self, segs, r=0.0, poly=None):
        return B.Cu("", "x", frozenset(("top",)), segs, r, poly)

    def test_round_pads_and_tracks(self):
        a = self.cu([((0, 0), (0, 0))], 1.0)
        b = self.cu([((5, 0), (5, 0))], 1.5)
        self.assertAlmostEqual(B.gap(a, b), 2.5, places=12)  # centres 5 apart, radii 1 and 1.5
        t = self.cu([((-10, 3), (10, 3))], 0.5)  # a track 3 above, 1 wide
        self.assertAlmostEqual(B.gap(a, t), 1.5, places=12)
        cross = self.cu([((0, -10), (0, 10))], 0.1)
        self.assertLess(B.gap(t, cross), 0)  # crossing tracks overlap

    def test_square_pad_corner(self):
        sq = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
        pad = self.cu(list(zip(sq, sq[1:] + sq[:1])), 0.0, sq)
        hole = self.cu([((3, 3), (3, 3))], 1.0)
        self.assertAlmostEqual(B.gap(pad, hole), math.hypot(2, 2) - 1, places=12)  # nearest is the corner
        inside = self.cu([((0.2, 0.3), (0.2, 0.3))], 0.1)
        self.assertLess(B.gap(pad, inside), 0)

    def test_rotated_footprint(self):
        pl = B.PlacementVal("J", B.header(3), 10 * MM, 20 * MM, math.radians(90), ["", "", ""])
        x, y = pl.to_board(B.header(3).pads[1].x, B.header(3).pads[1].y)
        self.assertAlmostEqual(x, 10 * MM + 2.54 * MM, places=12)  # pins run down; turned 90 deg they run right
        self.assertAlmostEqual(y, 20 * MM, places=12)


class RuleCheck(unittest.TestCase):
    def test_the_example_passes(self):
        v = board()
        self.assertEqual(v["m.rules"].status, "pass", v["m.rules"].message)
        w = width_for_current(3.0, 35e-6, 10.0, internal=False)
        # IPC-2221 by hand: (3 / (0.048 * 10^0.44))^(1 / 0.725) mil^2 over a 1.378 mil thick layer
        area = (3 / (0.048 * 10 ** 0.44)) ** (1 / 0.725)
        self.assertAlmostEqual(w, area / (35e-6 / 25.4e-6) * 25.4e-6, places=12)
        self.assertIn(f"needs {w / MM:.3g} mm (IPC-2221 for 3 A", v["m.rules"].message)

    def test_narrow_power_track(self):
        v = board(edits=[('[[9 mm, 7 mm], [40.54 mm, 7 mm], [40.54 mm, 28 mm]], width: 1.5 mm',
                          '[[9 mm, 7 mm], [40.54 mm, 7 mm], [40.54 mm, 28 mm]], width: 1 mm')])
        self.assertEqual(v["m.rules"].status, "fail")
        self.assertIn("VBAT: 1 mm track too narrow, needs 1.37 mm", v["m.rules"].message)
        # without the branch's own current the capacitor's 0.5 mm stub would need the full 1.37 mm
        v = board(edits=[('[[29.0875 mm, 9.5 mm], [29.0875 mm, 7 mm]], width: 0.5 mm, current: 0.5 A)',
                          '[[29.0875 mm, 9.5 mm], [29.0875 mm, 7 mm]], width: 0.5 mm)')])
        self.assertIn("VBAT: 0.5 mm track too narrow", v["m.rules"].message)

    def test_unrouted_net(self):
        v = board(edits=[('[[8 mm, 30 mm], [34 mm, 30 mm], [34 mm, 28 mm], [38 mm, 28 mm]]',
                          '[[8 mm, 30 mm], [34 mm, 30 mm], [34 mm, 28 mm], [36 mm, 28 mm]]')])
        self.assertEqual(v["m.rules"].status, "fail")
        self.assertIn("S1 is not routed", v["m.rules"].message)
        self.assertIn("J2 pad 1", v["m.rules"].message)

    def test_parts_and_holes(self):
        v = board(edits=[('at: [30 mm, 9.5 mm], nets: ["VBAT", "GND"])', 'at: [9 mm, 9 mm], nets: ["VBAT", "GND"])')])
        self.assertIn("C1 and J1 overlap", v["m.rules"].message.replace("J1 and C1", "C1 and J1"))
        v = board(edits=[('brd.hole(at: [3.5 mm, 31.5 mm], diameter: 3.2 mm)',
                          'brd.hole(at: [6 mm, 31.5 mm], diameter: 3.2 mm)')])
        self.assertIn("is under a part", v["m.rules"].message.replace("overlap", "is under a part"))
        v = board(edits=[('brd.hole(at: [46.5 mm, 3.5 mm], diameter: 3.2 mm)',
                          'brd.hole(at: [48.5 mm, 3.5 mm], diameter: 3.2 mm)')])
        self.assertIn("from the edge", v["m.rules"].message)

    def test_refusals(self):
        self.assertIn("BOARD_INVALID", codes(src(GOOD.replace('brd.net("S3")', 'brd.net("S4")'))))
        self.assertIn("BOARD_INVALID", codes(src(GOOD.replace('servo("J4"', 'servo("J3"'))))
        self.assertIn("TYPE_MISMATCH", codes(src(GOOD.replace('brd.chip("0805")', 'brd.chip("0201")'))))
        self.assertIn("TYPE_MISMATCH", codes(src(GOOD.replace('layer: "bottom", width: 1.5 mm',
                                                              'layer: "inner", width: 1.5 mm'))))
        self.assertIn("BOARD_INVALID", codes(src("export const p = brd.pad(\"1\", at: [0 mm, 0 mm], "
                                                 "size: [1 mm, 1 mm], drill: 2 mm);")))


@unittest.skipUnless(HAVE_KICAD, "needs KiCad (kicad-cli)")
class AgainstKiCad(unittest.TestCase):
    def drc(self, edits=()):
        return B.run_drc(board(edits=edits)["m.board"])

    def test_clean_board_passes_kicad(self):
        st, lines = self.drc()
        self.assertEqual(st, "pass", "\n".join(lines))
        self.assertIn("0 errors, 0 unconnected", lines[0])

    def test_same_clearance_as_kicad(self):
        # a square pad's corner near a mounting hole: both measure the same gap
        edits = [('at: [9 mm, 7 mm], rotation: 90 deg, nets: ["VBAT", "GND"])',
                  'at: [6 mm, 6 mm], rotation: 90 deg, nets: ["VBAT", "GND"])'),
                 ('[[9 mm, 7 mm], [40.54 mm, 7 mm]', '[[6 mm, 6 mm], [6 mm, 7 mm], [40.54 mm, 7 mm]'),
                 ('[[9 mm, 12.08 mm], [16 mm, 12.08 mm]', '[[6 mm, 11.08 mm], [16 mm, 11.08 mm], [16 mm, 12.08 mm]')]
        v = board(edits=edits)
        mine = [float(x) for x in re.findall(r"(\d+\.\d+) mm apart, at least 0.25", v["m.rules"].message)]
        st, lines = B.run_drc(v["m.board"])
        theirs = kicad_actual("\n".join(lines))
        self.assertEqual((v["m.rules"].status, st), ("fail", "fail"))
        self.assertTrue(mine and theirs)
        self.assertAlmostEqual(min(mine), min(theirs), places=4)  # 0.0971 mm, to KiCad's four decimals

    def test_same_short_and_same_unrouted_net(self):
        st, lines = self.drc([('at: [30 mm, 9.5 mm], nets: ["VBAT", "GND"])', 'at: [30 mm, 8 mm], nets: ["VBAT", "GND"])')])
        self.assertEqual(st, "fail")
        self.assertIn("shorting_items", "\n".join(lines))
        edits = [('[[8 mm, 30 mm], [34 mm, 30 mm], [34 mm, 28 mm], [38 mm, 28 mm]]',
                  '[[8 mm, 30 mm], [34 mm, 30 mm], [34 mm, 28 mm], [36 mm, 28 mm]]')]
        st, lines = self.drc(edits)
        self.assertEqual(st, "fail")
        self.assertIn("1 unconnected", lines[0])


@unittest.skipUnless(HAVE_KICAD, "needs KiCad (kicad-cli)")
class FabFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.board = board()["m.board"]
        cls.files = B.build(cls.board, Path(cls.tmp.name) / "a")
        cls.fab = Path(cls.tmp.name) / "a" / "gerbers"

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def flashes(self, layer):
        """(x, y) in mm of every pad flashed on a copper layer, read from the Gerber itself."""
        text = (self.fab / f"servo_power-{layer}.gbr").read_text(encoding="utf-8")
        self.assertIn("%FSLAX46Y46*%", text)
        self.assertIn("%MOMM*%", text)
        return sorted((int(x) / 1e6, int(y) / 1e6) for x, y in re.findall(r"^X(-?\d+)Y(-?\d+)D03\*$", text, re.M))

    def test_pads_land_where_daponte_put_them(self):
        want = sorted((round(x / MM, 4), round(y / MM, 4)) for pl in self.board.parts for p in pl.fp.pads
                      for x, y in [pl.to_board(p.x, p.y)])
        want += [(round(v.x / MM, 4), round(v.y / MM, 4)) for v in self.board.vias]
        got = [(round(x, 4), round(y, 4)) for x, y in self.flashes("F_Cu")]
        self.assertEqual(got, sorted(want))  # Gerber is y-up, like Da Ponte: no flip needed

    def test_drills(self):
        pth = (self.fab / "servo_power-PTH.drl").read_text(encoding="utf-8")
        npth = (self.fab / "servo_power-NPTH.drl").read_text(encoding="utf-8")

        def holes(text):
            tools = {t: float(d) for t, d in re.findall(r"^(T\d+)C(\d+\.\d+)", text, re.M)}
            out, tool = [], None
            for ln in text.splitlines():
                if re.fullmatch(r"T\d+", ln):
                    tool = ln
                m = re.fullmatch(r"X(-?\d+\.\d+)Y(-?\d+\.\d+)", ln)
                if m:
                    out.append((tools[tool], float(m[1]), float(m[2])))
            return sorted(out)

        through = sum(len(pl.fp.pads) for pl in self.board.parts if pl.fp.pads[0].drill)
        self.assertEqual(len(holes(pth)), through + len(self.board.vias))  # 18 pins and a via
        self.assertEqual([(d, x, y) for d, x, y in holes(npth)],
                         sorted((3.2, h.x / MM, h.y / MM) for h in self.board.holes))
        self.assertIn((0.4, 32.5, 9.5), holes(pth))  # the via, at Da Ponte's y (the drill file is y-up too)

    def test_outline(self):
        text = (self.fab / "servo_power-Edge_Cuts.gbr").read_text(encoding="utf-8")
        xs = [int(x) / 1e6 for x in re.findall(r"X(-?\d+)Y", text)]
        ys = [int(y) / 1e6 for y in re.findall(r"Y(-?\d+)D0[12]", text)]
        self.assertEqual((min(xs), max(xs), min(ys), max(ys)), (0.0, 50.0, 0.0, 35.0))

    def test_the_same_board_builds_to_the_same_bytes(self):
        again = B.build(self.board, Path(self.tmp.name) / "b")
        za = [f for f in self.files if f.suffix == ".zip"][0].read_bytes()
        zb = [f for f in again if f.suffix == ".zip"][0].read_bytes()
        self.assertEqual(za, zb)
        self.assertNotIn("CreationDate", "".join(f.read_text(encoding="utf-8") for f in self.fab.iterdir()))


if __name__ == "__main__":
    unittest.main()
