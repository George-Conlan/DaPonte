"""Boards past two layers, pours and parts on the bottom. A 4-layer tracker board with a ground pour on in1, tracks on
in1 and in2, a blind via and a surface-mount chip and capacitor on the bottom is checked by Da Ponte and by KiCad;
the two agree when it is right and when it is broken, and the Gerbers KiCad writes put every bottom pad where Da
Ponte puts it. (tests/fixtures/eval_std/board_layers.dp is the same board; test_eval_in_daponte checks that the
native compiler prints and writes it alike.)"""

import math
import re
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values

from daponte import std_board as B
from daponte.electronics import width_for_current
from daponte.pcb_refresh import kicad_cli

MM = 1e-3
HAVE_KICAD = kicad_cli() is not None
ROOT = Path(__file__).resolve().parent
TRACKER = (ROOT / "fixtures" / "eval_std" / "board_layers.dp").read_text(encoding="utf-8")
BOTTOM_SCH = (ROOT / "fixtures" / "eval_std" / "board_bottom_schematic.dp").read_text(encoding="utf-8")
NO_DRC = TRACKER.replace("export const k = brd.drc(b);\n", "")


def tracker(edits=(), drc=False):
    text = TRACKER if drc else NO_DRC
    for o, n in edits:
        assert text.count(o) == 1, o
        text = text.replace(o, n)
    return values(text)


def codes(text):
    r = check_text(text)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


def small(body: str) -> str:
    return ("module t {\n@electrical module m {\n    import std.board as brd;\n" + body + "\n}\n}\n")


class Layers(unittest.TestCase):
    def test_the_tracker_passes(self):
        v = tracker()
        self.assertEqual(v["m.r"].status, "pass", v["m.r"].message)
        self.assertIn("4 layers", v["m.b"].daponte_fmt())
        self.assertIn("external- and internal-layer widths", v["m.r"].message)

    def test_stack(self):
        self.assertEqual(B.stack(2), ["top", "bottom"])
        self.assertEqual(B.stack(6), ["top", "in1", "in2", "in3", "in4", "bottom"])
        self.assertEqual([B.kicad_layer(x) for x in B.stack(4)], ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"])

    def test_inner_tracks_are_sized_as_internal(self):
        # an inner layer sheds heat worse: IPC-2221 halves k, so a 2 A track on in2 must be wider than on the top
        edits = [('brd.net("VCC", current: 0.3 A)', 'brd.net("VCC", current: 2 A)')]
        v = tracker(edits)
        inner = width_for_current(2.0, 35e-6, 10.0, internal=True)
        self.assertGreater(inner, width_for_current(2.0, 35e-6, 10.0, internal=False))
        self.assertIn(f"needs {inner / MM:.3g} mm (IPC-2221 for 2 A at 10 K rise in 35 um copper on an inner layer)",
                      v["m.r"].message)

    def test_a_track_on_in1_does_not_touch_a_track_on_in2(self):
        # SDA runs on in1 right over SCL on in2 (x 12 mm to 26.8 mm along y = 10 mm): different layers, no clash
        self.assertNotIn("SDA (", tracker()["m.r"].message.split("clearance")[0])
        v = tracker([('brd.track("SCL", layer: "in2", points: [[5 mm, 14.38 mm]',
                      'brd.track("SCL", layer: "in1", points: [[5 mm, 14.38 mm]')])
        self.assertIn("short", v["m.r"].message)

    def test_through_hole_pads_and_vias_are_on_every_layer(self):
        cu = B.copper(tracker()["m.b"])
        j1 = [c for c in cu if c.what == "J1 pad 2"][0]
        self.assertEqual(j1.layers, frozenset(B.stack(4)))
        blind = [c for c in cu if c.what.startswith("via SCL")][0]
        self.assertEqual(blind.layers, frozenset(("in2", "bottom")))

    def test_a_blind_via_misses_the_layers_it_does_not_reach(self):
        # the blind SCL via (in2 to bottom) sits 0.8 mm from the SDA track on in1: a through via there would short it
        v = tracker([('brd.via("SCL", at: [26.8 mm, 15.635 mm], from: "in2", to: "bottom")',
                      'brd.via("SCL", at: [27.3 mm, 15.635 mm], from: "in2", to: "bottom")'),
                     ('[26.8 mm, 10 mm], [26.8 mm, 15.635 mm]', '[27.3 mm, 10 mm], [27.3 mm, 15.635 mm]'),
                     ('points: [[26.8 mm, 15.635 mm], [24.475 mm, 15.635 mm]]',
                      'points: [[27.3 mm, 15.635 mm], [24.475 mm, 15.635 mm]]')])
        self.assertEqual(v["m.r"].status, "pass", v["m.r"].message)
        v = tracker([('brd.via("SCL", at: [26.8 mm, 15.635 mm], from: "in2", to: "bottom")',
                      'brd.via("SCL", at: [27.3 mm, 15.635 mm])'),
                     ('[26.8 mm, 10 mm], [26.8 mm, 15.635 mm]', '[27.3 mm, 10 mm], [27.3 mm, 15.635 mm]'),
                     ('points: [[26.8 mm, 15.635 mm], [24.475 mm, 15.635 mm]]',
                      'points: [[27.3 mm, 15.635 mm], [24.475 mm, 15.635 mm]]')])
        self.assertIn("track SDA (4) (SDA) and via SCL at (27.3, 15.635) mm (SCL): short", v["m.r"].message)

    def test_the_kicad_file_lists_the_inner_layers_and_the_stackup(self):
        pcb = B.kicad_pcb(tracker()["m.b"])
        self.assertIn('(0 "F.Cu" signal) (1 "In1.Cu" signal) (2 "In2.Cu" signal) (31 "B.Cu" signal)', pcb)
        self.assertIn('(layer "In1.Cu" (type "copper") (thickness 0.035))', pcb)
        # four 35 um coppers and two 10 um masks leave 1.44 mm of FR4 in three layers
        self.assertEqual(pcb.count("(thickness 0.48) (material \"FR4\")"), 3)
        self.assertIn('(layer "In2.Cu") (net', pcb)
        self.assertIn('(via blind (at 26.8 -15.635) (size 0.8) (drill 0.4) (layers "In2.Cu" "B.Cu")', pcb)
        self.assertEqual(B.gerber_layers(tracker()["m.b"]).split(",")[:4], ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"])
        two = B.kicad_pcb(B.BoardVal(**{**vars(tracker()["m.b"]), "layers": 2, "tracks": [], "vias": [], "pours": []}))
        self.assertIn("(setup (pad_to_mask_clearance 0))", two)  # a 2-layer board is written as before
        self.assertNotIn("In1.Cu", two)

    def test_refusals(self):
        board = 'export const b = brd.board(name: "x", {extra}outline: [[0 mm, 0 mm], [20 mm, 0 mm], [20 mm, 20 mm]], ' \
                'nets: [brd.net("A")], parts: [brd.place("J1", brd.header(pins: 1), at: [5 mm, 5 mm], nets: ["A"])]{more});'
        self.assertIn("BOARD_INVALID", codes(small(board.format(extra="layers: 5, ", more=""))))
        self.assertIn("BOARD_INVALID", codes(small(board.format(extra="", more=', tracks: [brd.track("A", layer: "in1", '
                                                                 'points: [[5 mm, 5 mm], [9 mm, 5 mm]], width: 0.3 mm)]'))))
        self.assertIn("BOARD_INVALID", codes(small(board.format(extra="layers: 4, ", more=', vias: [brd.via("A", at: [9 mm, '
                                                                 '9 mm], from: "top", to: "in3")]'))))
        self.assertIn("TYPE_MISMATCH", codes(small('export const t = brd.track("A", layer: "in7", points: [[0 mm, 0 mm], '
                                                   '[1 mm, 0 mm]], width: 1 mm);')))
        self.assertIn("TYPE_MISMATCH", codes(small('export const v = brd.via("A", at: [0 mm, 0 mm], to: "middle");')))
        self.assertIn("BOARD_INVALID", codes(small('export const v = brd.via("A", at: [0 mm, 0 mm], from: "in1", to: "in1");')))


class Pours(unittest.TestCase):
    def test_the_pour_joins_ground(self):
        v = tracker()
        self.assertIn("✓ every net's pads are joined", v["m.r"].message)
        self.assertIn("the GND pour on in1 joins the 4 pads and vias of GND inside it", v["m.r"].message)

    def test_without_the_pour_ground_is_not_joined(self):
        v = tracker([('pours: [brd.pour(net: "GND", layer: "in1")],', "")])
        self.assertEqual(v["m.r"].status, "fail")
        self.assertIn("GND is not routed", v["m.r"].message)

    def test_a_pour_joins_only_what_it_covers_on_its_own_layer(self):
        # on the bottom it covers no ground pad that matters: J1.2 is through-hole, but the vias stay apart
        v = tracker([('brd.pour(net: "GND", layer: "in1")', 'brd.pour(net: "GND", layer: "in2")')])
        self.assertEqual(v["m.r"].status, "pass", v["m.r"].message)  # through pads and vias are on in2 as well
        v = tracker([('brd.pour(net: "GND", layer: "in1")',
                      'brd.pour(net: "GND", layer: "in1", outline: [[0 mm, 0 mm], [20 mm, 0 mm], [20 mm, 26 mm], [0 mm, 26 mm]])')])
        self.assertIn("GND is not routed", v["m.r"].message)  # the vias at x > 20 mm are outside it
        self.assertIn("joins the 1 pads and vias", v["m.r"].message)
        v = tracker([('brd.pour(net: "GND", layer: "in1")',
                      'brd.pour(net: "GND", layer: "bottom", outline: [[0 mm, 0 mm], [36 mm, 0 mm], [36 mm, 26 mm]])')])
        # below the diagonal from (0, 0) to (36, 26) lie the ground vias of U1 and C2; J1's pad and C1's via are above
        self.assertIn("joins the 3 pads and vias", v["m.r"].message)
        self.assertIn("✗ GND is not routed: U1 pad 4, C2 pad 2 is not joined to J1 pad 2, C1 pad 1", v["m.r"].message)

    def test_other_nets_are_not_measured_against_the_pour(self):
        # SDA's track runs across the ground pour on in1: KiCad keeps the fill clear of it, so it is no clash
        self.assertNotIn("✗", tracker()["m.r"].message)

    def test_the_zone_kicad_fills(self):
        pcb = B.kicad_pcb(tracker()["m.b"])
        zone = pcb[pcb.index("(zone"):]
        self.assertIn('(net_name "GND") (layer "In1.Cu")', zone)
        self.assertIn("(connect_pads (clearance 0.2))", zone)  # thermal reliefs, the board's clearance
        self.assertIn("(min_thickness 0.2)", zone)
        self.assertIn("(polygon (pts (xy 0 -0) (xy 36 -0) (xy 36 -26) (xy 0 -26))", zone)  # the board's outline
        v = tracker([('brd.pour(net: "GND", layer: "in1")', 'brd.pour(net: "GND", layer: "in1", clearance: 0.4 mm, thermal: false)')])
        self.assertIn("(connect_pads yes (clearance 0.4))", B.kicad_pcb(v["m.b"]))

    def test_refusals(self):
        self.assertIn("BOARD_INVALID", codes(small('export const z = brd.pour(net: "A", layer: "top", clearance: 0 mm);')))
        self.assertIn("TYPE_MISMATCH", codes(small('export const z = brd.pour(net: "A", layer: "in9");')))


class Bottom(unittest.TestCase):
    def test_a_bottom_part_is_mirrored(self):
        top = B.PlacementVal("U", B.soic(8), 20 * MM, 15 * MM, 0.0, [""] * 8)
        bottom = B.PlacementVal("U", B.soic(8), 20 * MM, 15 * MM, 0.0, [""] * 8, "bottom")
        p1 = B.soic(8).pads[0]  # pin 1, top left on the top
        self.assertAlmostEqual(top.to_board(p1.x, p1.y)[0], 17.525 * MM, places=12)
        self.assertAlmostEqual(bottom.to_board(p1.x, p1.y)[0], 22.475 * MM, places=12)  # seen from the top, on the right
        self.assertAlmostEqual(bottom.to_board(p1.x, p1.y)[1], top.to_board(p1.x, p1.y)[1], places=12)
        # turned first, then flipped: 90 deg on the bottom sends local +x to board +y, local +y to board +x
        turned = B.PlacementVal("U", B.soic(8), 0.0, 0.0, math.radians(90), [""] * 8, "bottom")
        x, y = turned.to_board(1.0, 2.0)
        self.assertAlmostEqual(x, 2.0, places=12)
        self.assertAlmostEqual(y, 1.0, places=12)
        self.assertEqual(B._fp_angle(turned), 90.0)
        self.assertEqual(B._fp_angle(bottom), 180.0)

    def test_bottom_pads_are_on_the_bottom(self):
        cu = B.copper(tracker()["m.b"])
        self.assertEqual([c for c in cu if c.what == "U1 pad 1"][0].layers, frozenset(("bottom",)))
        self.assertEqual([c for c in cu if c.what == "C2 pad 1"][0].layers, frozenset(("top",)))
        # a top track right over a bottom pad of another net is no clash; on the bottom it is a short
        add = 'brd.track("SCL", points: [[24.475 mm, 14.9 mm], [24.475 mm, 17.5 mm]], width: 0.25 mm),\n             '
        v = tracker([('brd.track("SCL", layer: "in2"', add + 'brd.track("SCL", layer: "in2"')])
        self.assertNotIn("short", v["m.r"].message)
        v = tracker([('brd.track("SCL", layer: "in2"', add.replace('brd.track("SCL", ', 'brd.track("SCL", layer: "bottom", ')
                      + 'brd.track("SCL", layer: "in2"')])
        self.assertIn("U1 pad 1 (SDA) and track SCL", v["m.r"].message)

    def test_courtyards_collide_only_on_one_side(self):
        on_top = 'brd.place("R1", brd.chip("0805"), at: [22 mm, 15 mm]),\n            '
        v = tracker([('brd.place("C2"', on_top + 'brd.place("C2"')])
        self.assertIn("✓ no parts overlap", v["m.r"].message)
        v = tracker([('brd.place("C2"', on_top.replace("15 mm])", '15 mm], side: "bottom")') + 'brd.place("C2"')])
        self.assertIn("overlap", v["m.r"].message)

    def test_the_kicad_file_flips_the_footprint(self):
        pcb = B.kicad_pcb(tracker()["m.b"])
        u1 = pcb[pcb.index('(footprint "SOIC-8'):]
        u1 = u1[:u1.index("\n  )")]
        self.assertIn('(layer "B.Cu") (at 22 -15 180)', u1)
        self.assertIn('(pad "1" smd rect (at -2.475 1.905 180) (size 1.95 0.6) (layers "B.Cu" "B.Paste" "B.Mask")', u1)
        self.assertIn('(layer "B.SilkS") (effects (font (size 1 1) (thickness 0.15)) (justify mirror)))', u1)
        self.assertIn('(layer "B.CrtYd")', u1)
        self.assertIn('(footprint "Chip_0603" (layer "B.Cu") (at 24 -19.5 90)', pcb)

    def test_a_library_footprint_flips_as_kicad_flips_it(self):
        from daponte import kicad_lib as K

        k = B._flipped(["fp_line", ["start", "-1.5", "0.7"], ["end", "1", "-0"], ["layer", K.Str("F.SilkS")]])
        self.assertEqual(k, ["fp_line", ["start", "-1.5", "-0.7"], ["end", "1", "-0"], ["layer", "B.SilkS"]])
        pad = B._flipped(["pad", K.Str("1"), "smd", "roundrect", ["at", "-0.9125", "0.4", "90"],
                          ["layers", K.Str("F.Cu"), K.Str("F.Mask"), K.Str("F.Paste")]])
        self.assertEqual(pad[4], ["at", "-0.9125", "-0.4", "90"])
        self.assertEqual([str(x) for x in pad[5]], ["layers", "B.Cu", "B.Mask", "B.Paste"])
        self.assertEqual(B._turned(pad[4], 180.0, True), ["at", "-0.9125", "-0.4", "90"])  # 180 - 90
        text = B._flipped(["fp_text", "user", ["effects", ["font", ["size", "1", "1"]], ["justify", "left"]]])
        self.assertEqual(text[2][2], ["justify", "left", "mirror"])
        model = ["model", K.Str("x.step"), ["offset", ["xyz", "0", "1", "0"]]]
        self.assertEqual(B._flipped(model), model)

    def test_refusals(self):
        self.assertIn("TYPE_MISMATCH", codes(small('export const p = brd.place("U1", brd.soic(pins: 8), at: [0 mm, 0 mm], '
                                                   'side: "under");')))
        self.assertIn("TYPE_MISMATCH", codes(small('export const p = brd.at("U1", [0 mm, 0 mm], side: "back");')))


@unittest.skipUnless(HAVE_KICAD, "needs KiCad (kicad-cli)")
class AgainstKiCad(unittest.TestCase):
    def test_the_tracker_passes_kicad(self):
        v = tracker(drc=True)
        self.assertEqual(v["m.k"].status, "pass", v["m.k"].message)
        self.assertIn("0 errors, 0 unconnected, 0 warnings", v["m.k"].message)

    def test_without_the_pour_kicad_finds_ground_unconnected(self):
        v = tracker([('pours: [brd.pour(net: "GND", layer: "in1")],', "")])
        st, lines = B.run_drc(v["m.b"])
        self.assertEqual(st, "fail")
        self.assertIn("unconnected: a missing connection on net GND", "\n".join(lines))

    def test_the_same_short_on_an_inner_layer(self):
        v = tracker([('brd.track("SCL", layer: "in2", points: [[5 mm, 14.38 mm]',
                      'brd.track("SCL", layer: "in1", points: [[5 mm, 14.38 mm]')])
        st, lines = B.run_drc(v["m.b"])
        self.assertEqual((v["m.r"].status, st), ("fail", "fail"))
        self.assertIn("tracks_crossing: Tracks crossing (Track [SCL] on In1.Cu", "\n".join(lines))

    def test_the_same_clearance_beside_a_turned_bottom_part(self):
        # a via just off pad 1's outer corner of a turned SOIC: Da Ponte and KiCad measure the same gap on both sides
        for side in ("top", "bottom"):
            for rot in (0, 30, -120):
                pl = B.PlacementVal("U1", B.soic(8), 20 * MM, 15 * MM, math.radians(rot), [""] * 8, side)
                p = pl.fp.pads[0]
                cx, cy = pl.to_board(p.x - p.w / 2 - 0.3 * MM, p.y + p.h / 2 + 0.3 * MM)
                v = values(small(f'''export const b = brd.board(name: "t", outline: [[0 mm, 0 mm], [40 mm, 0 mm], [40 mm, 30 mm], [0 mm, 30 mm]],
  nets: [brd.net("A"), brd.net("X")],
  parts: [brd.place("U1", brd.soic(pins: 8), at: [20 mm, 15 mm], rotation: {rot} deg, side: "{side}", nets: ["A"])],
  vias: [brd.via("X", at: [{cx / MM} mm, {cy / MM} mm], diameter: 0.6 mm, drill: 0.3 mm)]);
export const r = brd.check(b);'''))
                mine = re.findall(r"(\d+\.\d+) mm apart, at least", v["m.r"].message)
                st, lines = B.run_drc(v["m.b"])
                theirs = re.findall(r"actual (\d+\.\d+) mm", "\n".join(lines))
                self.assertEqual(mine, ["0.1243"], (side, rot))
                self.assertEqual(theirs, ["0.1243"], (side, rot, lines))

    def test_library_footprints_on_the_bottom_pass_with_schematic_parity(self):
        r = check_text(BOTTOM_SCH)
        self.assertTrue(r.ok)
        v = {s.qualified: x for s, x in evaluate(r).values}
        self.assertEqual(v["power.pcb_rules"].status, "pass", v["power.pcb_rules"].message)
        self.assertEqual(v["power.pcb_kicad"].status, "pass", v["power.pcb_kicad"].message)
        self.assertIn("0 errors, 0 unconnected, 0 warnings", v["power.pcb_kicad"].message)


@unittest.skipUnless(HAVE_KICAD, "needs KiCad (kicad-cli)")
class FabFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.board = tracker()["m.b"]
        cls.files = B.build(cls.board, Path(cls.tmp.name) / "a")
        cls.fab = Path(cls.tmp.name) / "a" / "gerbers"

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def flashes(self, layer):
        text = (self.fab / f"tracker-{layer}.gbr").read_text(encoding="utf-8")
        return sorted((round(int(x) / 1e6, 4), round(int(y) / 1e6, 4))
                      for x, y in re.findall(r"^X(-?\d+)Y(-?\d+)D03\*$", text, re.M))

    def want(self, layer):
        pads = [pl.to_board(p.x, p.y) for pl in self.board.parts for p in pl.fp.pads if p.drill or pl.side == layer]
        vias = [(v.x, v.y) for v in self.board.vias if layer in v.layers(4)]
        return sorted((round(x / MM, 4), round(y / MM, 4)) for x, y in pads + vias)

    def test_every_pad_lands_where_daponte_put_it(self):
        self.assertEqual(self.flashes("F_Cu"), self.want("top"))
        self.assertEqual(self.flashes("B_Cu"), self.want("bottom"))  # the bottom SOIC and capacitor, mirrored
        self.assertEqual(self.flashes("In1_Cu"), self.want("in1"))  # no blind via on in1
        self.assertEqual(self.flashes("In2_Cu"), self.want("in2"))

    def test_the_pour_is_filled_in_the_gerber(self):
        text = (self.fab / "tracker-In1_Cu.gbr").read_text(encoding="utf-8")
        self.assertIn("G36*", text)  # a filled region: KiCad filled the zone before plotting
        self.assertNotIn("G36*", (self.fab / "tracker-In2_Cu.gbr").read_text(encoding="utf-8"))

    def test_the_blind_via_has_its_own_drill_file(self):
        names = sorted(p.name for p in self.fab.iterdir())
        self.assertIn("tracker-in2-back.drl", names)
        self.assertIn((0.4, 26.8, 15.635), [(float(d), float(x), float(y)) for d, x, y in self.drills("tracker-in2-back.drl")])

    def drills(self, name):
        text = (self.fab / name).read_text(encoding="utf-8")
        tools = dict(re.findall(r"^(T\d+)C(\d+\.\d+)", text, re.M))
        out, tool = [], None
        for ln in text.splitlines():
            if re.fullmatch(r"T\d+", ln):
                tool = ln
            m = re.fullmatch(r"X(-?\d+\.\d+)Y(-?\d+\.\d+)", ln)
            if m:
                out.append((tools[tool], m[1], m[2]))
        return out

    def test_the_same_board_builds_to_the_same_bytes(self):
        again = B.build(self.board, Path(self.tmp.name) / "b")
        za = [f for f in self.files if f.suffix == ".zip"][0].read_bytes()
        zb = [f for f in again if f.suffix == ".zip"][0].read_bytes()
        self.assertEqual(za, zb)


if __name__ == "__main__":
    unittest.main()
