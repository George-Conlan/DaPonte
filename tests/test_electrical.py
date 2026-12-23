"""@electrical / std.electrical: declared-value wiring checks (spec 9.9)."""

import unittest
from pathlib import Path

from helpers import check_text, codes, evaluate, values, wrap

ROOT = Path(__file__).resolve().parents[1]

PARTS = """
    const supply = elec.part(name: "supply", pins: [
        elec.pin(name: "out", kind: "power_out", voltage: 6 V, max_current: SUPPLY_A),
        elec.pin(name: "gnd", kind: "ground")]);
    const mcu = elec.part(name: "mcu", pins: [
        elec.pin(name: "vin", kind: "power_in", min: 4.5 V, max: 12 V, draw: 0.5 A),
        elec.pin(name: "io", kind: "signal_out", level: 3.3 V),
        elec.pin(name: "io2", kind: "signal_out", level: 3.3 V),
        elec.pin(name: "gnd", kind: "ground")]);
    const motor = elec.part(name: "servo", pins: [
        elec.pin(name: "vplus", kind: "power_in", min: 4.8 V, max: 6.6 V, draw: 2 A),
        elec.pin(name: "signal", kind: "signal_in", max: 6 V, min_high: MIN_HIGH),
        elec.pin(name: "gnd", kind: "ground")]);
"""

GOOD_WIRES = """
        elec.wire(from: supply.pins.out, to: mcu.pins.vin),
        elec.wire(from: supply.pins.out, to: motor.pins.vplus),
        elec.wire(from: mcu.pins.io, to: motor.pins.signal),
        elec.wire(from: supply.pins.gnd, to: mcu.pins.gnd),
        elec.wire(from: supply.pins.gnd, to: motor.pins.gnd)
"""


def circuit(wires: str = GOOD_WIRES, supply_a: str = "5 A", min_high: str = "2.5 V", extra: str = "") -> str:
    return wrap("@electrical module e {\nimport std.electrical as elec;\n"
                + PARTS.replace("SUPPLY_A", supply_a).replace("MIN_HIGH", min_high) + extra
                + "\nexport const c = elec.circuit(parts: [supply, mcu, motor], wires: [" + wires + "]);\n"
                + "export const load = elec.load(c, supply.pins.out);\n}")


def run_errors(src: str) -> tuple[list[str], str]:
    r = check_text(src)
    evaluate(r)
    text = "\n".join(d.render() for d in r.diags)
    return r.diags.codes(), text


class Electrical(unittest.TestCase):
    def test_good_circuit_and_load(self):
        v = values(circuit())
        self.assertAlmostEqual(v["e.load"].n, 2.5)

    def test_overcurrent(self):
        errs, text = run_errors(circuit(supply_a="2 A"))
        self.assertIn("ELEC_OVERCURRENT", errs)
        self.assertIn("2.5 A together", text)

    def test_supply_voltage_outside_device_range(self):
        src = circuit().replace("voltage: 6 V", "voltage: 7.4 V")
        errs, text = run_errors(src)
        self.assertIn("ELEC_VOLTAGE_MISMATCH", errs)
        self.assertIn("accepts 4.8–6.6 V", text)

    def test_signal_too_weak(self):
        errs, _ = run_errors(circuit(min_high="4 V"))
        self.assertIn("ELEC_SIGNAL_TOO_WEAK", errs)

    def test_signal_overvoltage(self):
        errs, _ = run_errors(circuit().replace('level: 3.3 V),\n        elec.pin(name: "io2"',
                                               'level: 6.6 V),\n        elec.pin(name: "io2"').replace(
            "max: 6 V, min_high", "max: 3.6 V, min_high"))
        self.assertIn("ELEC_VOLTAGE_MISMATCH", errs)

    def test_two_outputs_on_one_wire(self):
        errs, _ = run_errors(circuit(GOOD_WIRES + ", elec.wire(from: mcu.pins.io2, to: motor.pins.signal)"))
        self.assertIn("ELEC_DIRECTION", errs)

    def test_power_into_signal_pin(self):
        wires = GOOD_WIRES.replace("elec.wire(from: mcu.pins.io, to: motor.pins.signal)",
                                   "elec.wire(from: supply.pins.out, to: motor.pins.signal)")
        errs, _ = run_errors(circuit(wires))
        self.assertIn("ELEC_DIRECTION", errs)

    def test_unpowered_device(self):
        wires = GOOD_WIRES.replace("elec.wire(from: supply.pins.out, to: motor.pins.vplus),", "")
        errs, text = run_errors(circuit(wires))
        self.assertIn("ELEC_UNPOWERED", errs)
        self.assertIn("servo.vplus", text)

    def test_missing_common_ground(self):
        wires = GOOD_WIRES.replace("elec.wire(from: supply.pins.gnd, to: motor.pins.gnd)",
                                   "elec.wire(from: supply.pins.gnd, to: supply.pins.gnd)")
        errs, _ = run_errors(circuit(wires))
        self.assertIn("ELEC_NO_COMMON_GROUND", errs)

    def test_all_problems_reported_together(self):
        wires = GOOD_WIRES.replace("elec.wire(from: supply.pins.gnd, to: motor.pins.gnd)",
                                   "elec.wire(from: supply.pins.gnd, to: supply.pins.gnd)")
        r = check_text(circuit(wires, supply_a="1 A"))
        evaluate(r)
        d = r.diags.items[-1]
        all_codes = [d.code] + [n.split(":")[0] for n in d.notes]
        self.assertIn("ELEC_OVERCURRENT", all_codes)
        self.assertIn("ELEC_NO_COMMON_GROUND", all_codes)

    def test_unknown_pin_is_a_compile_error(self):
        src = circuit(GOOD_WIRES.replace("motor.pins.signal", "motor.pins.sig"))
        self.assertEqual(codes(src), ["ELEC_PIN_UNKNOWN"])

    def test_pin_fields_checked(self):
        bad_kind = circuit(extra='const x = elec.pin(name: "a", kind: "battery");')
        self.assertIn("ELEC_PIN_INVALID", codes(bad_kind))
        bad_unit = circuit().replace("voltage: 6 V", "voltage: 6 A")
        self.assertIn("TYPE_UNIT_MISMATCH", codes(bad_unit))
        errs, _ = run_errors(circuit(extra='const y = elec.pin(name: "a", kind: "ground", voltage: 5 V);'))
        self.assertIn("ELEC_PIN_INVALID", errs)

    def test_std_electrical_needs_electrical_module(self):
        self.assertEqual(codes(wrap("import std.electrical as elec;")), ["DOMAIN_CAPABILITY_REQUIRED"])

    # ---- converters (regulators, BECs): input current follows from the output load

    CONV = """
@electrical module e {
import std.electrical as elec;
const batt = elec.part(name: "battery", pins: [
    elec.pin(name: "out", kind: "power_out", voltage: 12 V, max_current: BATT_A),
    elec.pin(name: "gnd", kind: "ground")]);
const reg12 = elec.converter(name: "6 V reg", input_min: 7 V, input_max: 20 V, output: 6 V, max_current: 10 A,
                             efficiency: 0.8);
const reg5 = elec.converter(name: "5 V reg", input_min: 5.5 V, input_max: 12 V, output: 5 V, max_current: 3 A,
                            efficiency: 0.9);
const load6 = elec.part(name: "motor", pins: [
    elec.pin(name: "vin", kind: "power_in", min: 5 V, max: 7 V, draw: 4 A),
    elec.pin(name: "gnd", kind: "ground")]);
const load5 = elec.part(name: "logic", pins: [
    elec.pin(name: "vin", kind: "power_in", min: 4.5 V, max: 5.5 V, draw: 1.8 A),
    elec.pin(name: "gnd", kind: "ground")]);
export const c = elec.circuit(parts: [batt, reg12, reg5, load6, load5], wires: [
    elec.wire(from: batt.pins.out, to: reg12.pins.vin),
    elec.wire(from: reg12.pins.out, to: load6.pins.vin),
    elec.wire(from: reg12.pins.out, to: reg5.pins.vin),
    elec.wire(from: reg5.pins.out, to: load5.pins.vin),
    elec.wire(from: batt.pins.gnd, to: reg12.pins.gnd),
    elec.wire(from: batt.pins.gnd, to: reg5.pins.gnd),
    elec.wire(from: batt.pins.gnd, to: load6.pins.gnd),
    elec.wire(from: batt.pins.gnd, to: load5.pins.gnd)]);
export const at_battery = elec.load(c, batt.pins.out);
export const at_6v = elec.load(c, reg12.pins.out);
}
"""

    def test_converter_chain_computes_input_current(self):
        v = values(wrap(self.CONV.replace("BATT_A", "10 A")))
        i5_in = 1.8 * 5 / (0.9 * 6)          # 5 V regulator draws from the 6 V rail
        i6_out = 4 + i5_in                    # 6 V rail carries the motor and the 5 V regulator
        self.assertAlmostEqual(v["e.at_6v"].n, i6_out)
        self.assertAlmostEqual(v["e.at_battery"].n, i6_out * 6 / (0.8 * 12))

    def test_converter_load_can_overload_the_battery(self):
        errs, text = run_errors(wrap(self.CONV.replace("BATT_A", "1 A")))
        self.assertIn("ELEC_OVERCURRENT", errs)
        self.assertIn("battery.out can supply 1 A", text)

    def test_converter_input_range_checked(self):
        errs, _ = run_errors(wrap(self.CONV.replace("BATT_A", "10 A").replace("input_max: 20 V", "input_max: 9 V")))
        self.assertIn("ELEC_VOLTAGE_MISMATCH", errs)

    def test_converter_efficiency_must_be_a_fraction(self):
        errs, _ = run_errors(wrap(self.CONV.replace("BATT_A", "10 A").replace("efficiency: 0.8", "efficiency: 80")))
        self.assertIn("ELEC_PIN_INVALID", errs)

    def test_converter_loop(self):
        src = wrap("""@electrical module e {
import std.electrical as elec;
const a = elec.converter(name: "a", input_min: 1 V, input_max: 20 V, output: 5 V, max_current: 9 A);
const b = elec.converter(name: "b", input_min: 1 V, input_max: 20 V, output: 5 V, max_current: 9 A);
const dev = elec.part(name: "dev", pins: [elec.pin(name: "vin", kind: "power_in", min: 4 V, max: 6 V, draw: 1 A)]);
export const c = elec.circuit(parts: [a, b, dev], wires: [
    elec.wire(from: a.pins.out, to: b.pins.vin),
    elec.wire(from: b.pins.out, to: a.pins.vin),
    elec.wire(from: b.pins.out, to: dev.pins.vin)]);
}""")
        _, text = run_errors(src)  # reported as the main error or as one of the listed problems
        self.assertIn("ELEC_CONVERTER_LOOP", text)

    def test_wiring_example(self):
        from daponte.driver import check_file
        r = check_file(ROOT / "examples/wiring.dp")
        v = {s.qualified: x for s, x in evaluate(r).values}
        self.assertEqual(r.diags.codes(), [])
        self.assertAlmostEqual(v["arm_power.bec_load"].n, 13.0)
        self.assertAlmostEqual(v["arm_power.battery_load"].n, 13 * 6 / (0.9 * 7.4))


if __name__ == "__main__":
    unittest.main()
