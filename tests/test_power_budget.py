"""Power budgets (roadmap item 61; spec 9.9): duty-cycle phases, average vs peak current at a source through
converters, energy per cycle, and battery runtime with its assumptions."""

import unittest

from helpers import check_text, evaluate, values, wrap


def model(budget: str = "", battery_extra: str = "") -> str:
    return wrap(f"""@electrical module power {{
    import std.electrical as elec;
    export const pack = elec.battery(name: "2S LiPo", voltage: 7.4 V, capacity: 2200 [mA*h], max_current: 20 A{battery_extra});
    export const bec = elec.converter(name: "6 V BEC", input_min: 6 V, input_max: 26 V, output: 6 V,
                                      max_current: 15 A, efficiency: 0.9);
    export const mcu = elec.part(name: "ESP32", pins: [
        elec.pin(name: "vin", kind: "power_in", min: 4.5 V, max: 12 V, draw: 0.5 A),
        elec.pin(name: "gnd", kind: "ground")]);
    fn servo(label: Text) -> ElectricalPart = elec.part(name: label, pins: [
        elec.pin(name: "vplus", kind: "power_in", min: 4.8 V, max: 6.6 V, draw: 2.5 A),
        elec.pin(name: "gnd", kind: "ground")]);
    export const s1 = servo("shoulder");
    export const s2 = servo("elbow");
    export const rig = elec.circuit(parts: [pack, bec, mcu, s1, s2], wires: [
        elec.wire(from: pack.pins.out, to: bec.pins.vin), elec.wire(from: pack.pins.gnd, to: bec.pins.gnd),
        elec.wire(from: bec.pins.out, to: mcu.pins.vin), elec.wire(from: bec.pins.out, to: s1.pins.vplus),
        elec.wire(from: bec.pins.out, to: s2.pins.vplus), elec.wire(from: bec.pins.gnd, to: mcu.pins.gnd),
        elec.wire(from: bec.pins.gnd, to: s1.pins.gnd), elec.wire(from: bec.pins.gnd, to: s2.pins.gnd)]);
    const idle = elec.phase("idle", duration: 60 s, active: [mcu], others: 0.05);
    const move = elec.phase("move", duration: 10 s, active: [mcu, s1, s2]);
    {budget or 'export const b = elec.budget(rig, source: pack.pins.out, phases: [idle, move]);'}
}}""")


IDLE = 0.75 * 6 / (0.9 * 7.4)
MOVE = 5.5 * 6 / (0.9 * 7.4)
AVG = (60 * IDLE + 10 * MOVE) / 70


class Budget(unittest.TestCase):
    def test_average_peak_and_runtime(self):
        v = values(model("export const b = elec.budget(rig, source: pack.pins.out, phases: [idle, move]);\n"
                         "export const avg = b.average;\nexport const peak = b.peak;\nexport const e = b.energy;\n"
                         "export const t = b.runtime;\nexport const rep = b.report;"))
        self.assertAlmostEqual(v["power.avg"].n, AVG, places=9)
        self.assertAlmostEqual(v["power.peak"].n, MOVE, places=9)
        self.assertAlmostEqual(v["power.e"].n, 7.4 * AVG * 70, places=6)
        self.assertTrue(v["power.t"].present)
        self.assertAlmostEqual(v["power.t"].value.n, 2.2 * 0.8 * 3600 / AVG, places=3)
        self.assertIn("constant-current discharge", v["power.rep"])
        self.assertIn("move: 10 s at", v["power.rep"])

    def test_usable_fraction(self):
        v = values(model(battery_extra=", usable: 0.5"))
        self.assertAlmostEqual(v["power.b"].runtime(), 2.2 * 0.5 * 3600 / AVG, places=3)

    def test_converter_output_has_no_runtime(self):
        v = values(model("export const b = elec.budget(rig, source: bec.pins.out, phases: [idle, move]);\n"
                         "export const t = b.runtime;"))
        self.assertFalse(v["power.t"].present)
        self.assertAlmostEqual(v["power.b"].peak, 5.5, places=9)

    def test_peak_over_the_source_limit(self):
        src = model().replace("max_current: 20 A", "max_current: 3 A")
        r = check_text(src)
        evaluate(r)
        self.assertIn("ELEC_OVERCURRENT", r.diags.codes())

    def test_inputs(self):
        r = check_text(model("const bad = elec.budget(rig, source: pack.pins.out, phases: [idle, "
                             "elec.phase(\"x\", duration: 0 s, active: [mcu])]);\nexport const t = bad.peak;"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["POWER_BUDGET_INVALID"])
        self.assertEqual(check_text(model().replace("capacity: 2200 [mA*h]", "capacity: 2200 mA")).diags.codes(),
                         ["TYPE_UNIT_MISMATCH"])


if __name__ == "__main__":
    unittest.main()
