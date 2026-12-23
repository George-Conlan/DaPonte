"""Electrical sense in schematics (roadmap item 173c): a net's voltage band against each pin's absolute maximum, and
each logic output against the inputs it drives (high and low levels, and an input's own maximum). The levels are the
JEDEC ones; each case is worked by hand: LVCMOS33 drives LVCMOS33 with 0.4 V to spare each way, 5 V CMOS into a
3.3 V input needs a level shifter, LVCMOS18 cannot reach a 5 V CMOS input's 3.5 V high, and a 3.6 V pin on a
5 V ± 5 % rail is over by 1.65 V."""

import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import kicad_lib as K
from daponte import schematic as S
from daponte.pcb_refresh import kicad_cli

HAVE_KICAD = kicad_cli() is not None and K.kicad_share() is not None


def checked(logic: list = (), ratings: list = (), volts=None):
    """A two-part circuit: U1 drives U2's input on net SIG; the levels and ratings are what the test gives."""
    L = K.Libraries()
    parts = [S.Part("J1", L.symbol("Connector_Generic:Conn_01x03"),
                    "Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical", "in"),
             S.Part("U1", L.symbol("Connector_Generic:Conn_01x01"),
                    "Connector_PinHeader_2.54mm:PinHeader_1x01_P2.54mm_Vertical", "out"),
             S.Part("U2", L.symbol("Connector_Generic:Conn_01x01"),
                    "Connector_PinHeader_2.54mm:PinHeader_1x01_P2.54mm_Vertical", "in")]
    nets = [S.Net("+5V", ["J1.1"], driven=True, voltage=volts), S.Net("GND", ["J1.2"], driven=True),
            S.Net("SIG", ["U1.1", "U2.1", "J1.3"])]
    c = S.Circuit("t", "t", parts, nets, [], list(ratings), list(logic))
    return S.check(c, L)


@unittest.skipUnless(HAVE_KICAD, "needs KiCad's libraries")
class Electrical(unittest.TestCase):
    def test_compatible_levels(self):
        ok, lines = checked([S.Logic("U1.1", "lvcmos33", "output"), S.Logic("U2.1", "lvcmos33", "input")])
        self.assertTrue(ok, lines)
        self.assertTrue(any("0.4 V to spare high and 0.4 V low" in x for x in lines), lines)

    def test_five_volts_into_three(self):
        ok, lines = checked([S.Logic("U1.1", "cmos5", "output"), S.Logic("U2.1", "lvcmos33", "input")])
        self.assertFalse(ok)
        self.assertTrue(any("level shifter" in x for x in lines), lines)

    def test_too_low_a_high(self):
        ok, lines = checked([S.Logic("U1.1", "lvcmos18", "output"), S.Logic("U2.1", "cmos5", "input")])
        self.assertFalse(ok)
        self.assertTrue(any("its high is 1.35 V where U2.1 needs 3.5 V" in x for x in lines), lines)

    def test_three_three_into_ttl(self):  # the classic: LVCMOS33 drives a 5 V TTL input fine
        ok, lines = checked([S.Logic("U1.1", "lvcmos33", "output"), S.Logic("U2.1", "ttl5", "input")])
        self.assertTrue(ok, lines)

    def test_rating_against_the_rail(self):
        ok, lines = checked(ratings=[S.Rating("J1.1", 3.6)], volts=(4.75, 5.25))
        self.assertFalse(ok)
        self.assertTrue(any("rated 3.6 V at most, but net +5V reaches 5.25 V" in x for x in lines), lines)
        ok, _ = checked(ratings=[S.Rating("J1.1", 6.0)], volts=(4.75, 5.25))
        self.assertTrue(ok)

    def test_in_the_language(self):
        src = wrap("""    export @electrical module e {
        import std.schematic as sch;
        export const c = sch.schematic(name: "lv", parts: [
            sch.part("J1", "Connector_Generic:Conn_01x02", footprint: "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"),
            sch.part("U1", "Connector_Generic:Conn_01x01", footprint: "Connector_PinHeader_2.54mm:PinHeader_1x01_P2.54mm_Vertical")],
            nets: [sch.net("+5V", ["J1.1", "U1.1"], driven: true, voltage: 5 V ± 0.25 V),
                   sch.net("GND", ["J1.2"], driven: true)],
            ratings: [sch.rating("U1.1", max: 3.6 V)]);
        export const rules = sch.check(c);
    }""")
        v = values(src)
        self.assertEqual(v["e.rules"].status, "fail")
        self.assertIn("reaches 5.25 V", v["e.rules"].message)
        r = check_text(src.replace('ratings: [sch.rating("U1.1", max: 3.6 V)]',
                                   'logic: [sch.logic("U1.1", family: "lvttl", direction: "output")]'))
        self.assertEqual(r.diags.codes(), ["TYPE_MISMATCH"])


if __name__ == "__main__":
    unittest.main()
