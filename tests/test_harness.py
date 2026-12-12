"""Connectors, cables and mapping chains (roadmap item 62; spec 10.8.7, 9.9): mating checks, links traced
contact by contact through mates and cables, and current per contact and conductor."""

import unittest

from helpers import check_text, evaluate, values, wrap


def model(cable_map: str = "[[1, 1], [2, 2], [3, 3]]", cable_rating: str = "3 A", plug_family: str = "JST-XH",
          plug_gender: str = "plug", exit_contact: str = "1") -> str:
    return wrap(f"""@electrical module power {{
    import std.electrical as elec;
    export const psu = elec.part(name: "6 V supply", pins: [
        elec.pin(name: "out", kind: "power_out", voltage: 6 V, max_current: 10 A),
        elec.pin(name: "gnd", kind: "ground")]);
    export const servo = elec.part(name: "shoulder servo", pins: [
        elec.pin(name: "vplus", kind: "power_in", min: 4.8 V, max: 6.6 V, draw: 2.5 A),
        elec.pin(name: "gnd", kind: "ground")]);
    // board header J1 <- plug P1 == cable == plug P2 -> servo header J2
    const j1 = elec.connector(name: "J1", family: "JST-XH", gender: "receptacle", contacts: 3, rating: 3 A);
    const p1 = elec.connector(name: "P1", family: "{plug_family}", gender: "{plug_gender}", contacts: 3, rating: 3 A);
    const p2 = elec.connector(name: "P2", family: "JST-XH", gender: "plug", contacts: 3, rating: 3 A);
    const j2 = elec.connector(name: "J2", family: "JST-XH", gender: "receptacle", contacts: 3, rating: 3 A);
    const lead = elec.cable(name: "servo lead", from: p1, to: p2, map: {cable_map}, rating: {cable_rating});
    export const rig = elec.circuit(parts: [psu, servo],
        wires: [elec.link(from: psu.pins.out, to: servo.pins.vplus,
                          enter: elec.contact(j1, 1), exit: elec.contact(j2, {exit_contact})),
                elec.wire(from: psu.pins.gnd, to: servo.pins.gnd)],
        mates: [elec.mate(j1, p1), elec.mate(p2, j2)],
        cables: [lead]);
}}""")


def codes(src: str) -> list[str]:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


def message(src: str) -> str:
    r = check_text(src)
    evaluate(r)
    return r.diags.items[0].message


class Harness(unittest.TestCase):
    def test_straight_harness_checks_out(self):
        self.assertEqual(codes(model()), [])

    def test_crossed_cable_arrives_somewhere_else(self):
        src = model(cable_map="[[1, 3], [2, 2], [3, 1]]")
        self.assertEqual(codes(src), ["ELEC_MAPPING_MISMATCH"])
        self.assertIn("arrives at J2 contact 3, not J2 contact 1", message(src))

    def test_crossing_is_fine_when_declared(self):
        self.assertEqual(codes(model(cable_map="[[1, 3], [2, 2], [3, 1]]", exit_contact="3")), [])

    def test_unmapped_contact(self):
        src = model(cable_map="[[2, 2], [3, 3]]")
        self.assertEqual(codes(src), ["ELEC_MAPPING_MISMATCH"])
        self.assertIn("has no conductor in cable 'servo lead'", message(src))

    def test_mating_rules(self):
        self.assertEqual(codes(model(plug_family="Dupont")), ["ELEC_CONNECTOR_MISMATCH"])
        src = model(plug_gender="receptacle")
        self.assertEqual(codes(src), ["ELEC_CONNECTOR_MISMATCH"])
        self.assertIn("two of the same gender", message(src))

    def test_current_per_conductor(self):
        src = model(cable_rating="1 A")
        self.assertEqual(codes(src), ["ELEC_OVERCURRENT"])
        self.assertIn("carries 2.5 A, but cable 'servo lead' conductor to P2 contact 1 is rated 1 A", message(src))

    def test_contact_numbers_are_checked(self):
        self.assertEqual(codes(model(exit_contact="4")), ["ELEC_MAPPING_MISMATCH"])
        self.assertEqual(check_text(model(cable_map="[[1, 1, 1]]")).diags.codes(), ["TYPE_MISMATCH"])
        self.assertEqual(check_text(model(plug_gender="male")).diags.codes(), ["TYPE_MISMATCH"])


if __name__ == "__main__":
    unittest.main()
