"""Connector, Cable, Mate and Contact can be named in a signature, so a helper can make a header or a plug (found by
the arm's wiring, roadmap item 136)."""

import unittest

from helpers import check_text, evaluate, wrap

SRC = """@electrical module power {
    import std.electrical as elec;
    fn header(label: Text) -> Connector =
        elec.connector(name: label, family: "servo 3-pin 2.54 mm", gender: "receptacle", contacts: 3, rating: 3 A);
    fn plug(label: Text) -> Connector =
        elec.connector(name: label, family: "servo 3-pin 2.54 mm", gender: "plug", contacts: 3, rating: 3 A);
    fn power_pin(c: Connector) -> Contact = elec.contact(c, 2);
    export const psu = elec.part(name: "6 V supply", pins: [
        elec.pin(name: "out", kind: "power_out", voltage: 6 V, max_current: 10 A),
        elec.pin(name: "gnd", kind: "ground")]);
    export const servo = elec.part(name: "servo", pins: [
        elec.pin(name: "vplus", kind: "power_in", min: 4.8 V, max: 6.6 V, draw: DRAW),
        elec.pin(name: "gnd", kind: "ground")]);
    const j = header("J1");
    const p = plug("lead");
    export const rig = elec.circuit(parts: [psu, servo],
        wires: [elec.link(from: psu.pins.out, to: servo.pins.vplus, enter: power_pin(j), exit: power_pin(p)),
                elec.wire(from: psu.pins.gnd, to: servo.pins.gnd)],
        mates: [elec.mate(j, p)]);
}"""


def codes(src: str) -> list[str]:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class ConnectorHelpers(unittest.TestCase):
    def test_helpers_make_connectors_and_contacts(self):
        self.assertEqual(codes(wrap(SRC.replace("DRAW", "1.5 A"))), [])

    def test_the_contact_rating_still_applies(self):
        self.assertIn("ELEC_OVERCURRENT", codes(wrap(SRC.replace("DRAW", "4 A"))))


class UserTypesWin(unittest.TestCase):
    def test_a_record_named_like_a_domain_type(self):
        # the arm's catalog declares its own record Actuator; std.driver also has an Actuator
        src = wrap("""record Actuator { ratio: Scalar; }
fn doubled(a: Actuator) -> Actuator = Actuator(ratio: a.ratio * 2);
export const belt = doubled(Actuator(ratio: 1.5));""")
        self.assertEqual(codes(src), [])


if __name__ == "__main__":
    unittest.main()
