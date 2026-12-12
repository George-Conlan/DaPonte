"""Robot system integration (roadmap item 119): one value joining mechanics, actuators, controllers, sensors and
power, with cross-domain checks that pass, fail or stay unknown and say what they compared."""

import unittest

from helpers import check_text, values, wrap

POWER = """export @electrical module power {
    import std.electrical as elec;
    export const pack = elec.battery(name: "2S LiPo", voltage: 7.4 V, capacity: 2200 [mA*h], max_current: 20 A);
    export const bec = elec.converter(name: "6 V BEC", input_min: 6 V, input_max: 26 V, output: 6 V, max_current: 15 A, efficiency: 0.9);
    fn servo(label: Text) -> ElectricalPart = elec.part(name: label, pins: [
        elec.pin(name: "vplus", kind: "power_in", min: 4.8 V, max: 6.6 V, draw: 2.5 A), elec.pin(name: "gnd", kind: "ground")]);
    export const s1 = servo("shoulder");
    export const s2 = servo("elbow");
    export const rig = elec.circuit(parts: [pack, bec, s1, s2], wires: [
        elec.wire(from: pack.pins.out, to: bec.pins.vin), elec.wire(from: pack.pins.gnd, to: bec.pins.gnd),
        elec.wire(from: bec.pins.out, to: s1.pins.vplus), elec.wire(from: bec.pins.out, to: s2.pins.vplus),
        elec.wire(from: bec.pins.gnd, to: s1.pins.gnd), elec.wire(from: bec.pins.gnd, to: s2.pins.gnd)]);
    export const budget = elec.budget(rig, source: pack.pins.out, phases: [elec.phase("move", duration: 10 s, active: [s1, s2])]);
}"""


def model(system: str, max_age: str = "20 ms", sensor_rate: str = "100 Hz") -> str:
    return wrap(f"""frame base;
clock board;
export @mechanics module m {{
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -80 deg, upper: 80 deg, mass: 200 g),
        mech.revolute("elbow", axis: "y", offset: [200 mm, 0 mm, 0 mm], lower: -80 deg, upper: 80 deg, mass: 150 g)
    ], tool: [150 mm, 0 mm, 0 mm]);
}}
export @device module hw {{
    import std.driver as drv;
    import std.device as device;
    const servo = drv.pwm_servo(name: "MG996R", pulse: [500 us, 2500 us], range: [-90 deg, 90 deg], rate: 50 Hz);
    export const system = device.system(robot: m.arm, bindings: [
        device.bind(joint: "shoulder", actuator: servo, channel: 0, zero: 0 deg),
        device.bind(joint: "elbow", actuator: servo, channel: 1, zero: 0 deg)],
        faults: device.fault_policy(disconnected: "stop", stale: "hold", rejected: "hold", driver_error: "stop"));
}}
export @control(rate: 200 Hz, max_input_age: {max_age}) module ctl {{
    import std.control as control;
    export record State {{ c: Angle; }}
    export record Input {{ t: Angle; age: Time; }}
    export record Step {{ state: State; c: Angle; }}
    export const initial = State(c: 0 deg);
    export fn tick(state: State, input: Input) -> Step = Step(state: State(c: input.t), c: input.t);
    export fn on_stale(state: State) -> Step = Step(state: state, c: state.c);
    export const artifact = control.controller();
}}
export @sensor module sense {{
    import std.sensor as sensor;
    export const imu = sensor.define(name: "imu", range: [-180 deg, 180 deg], clock: board, rate: {sensor_rate},
                                     latency: 2 ms, calibration: "imu-1");
}}
{POWER}
module whole {{
    import std.system as sys;
    export const arm = {system};
    export const ready = sys.check(arm);
}}""")


FULL = ('sys.robot(name: "bench arm", mechanics: m.arm, devices: hw.system, controllers: [ctl.artifact], '
        "sensors: [sense.imu], power: power.budget, mass_budget: 1 kg)")


class System(unittest.TestCase):
    def test_a_consistent_system_passes_and_says_why(self):
        v = values(model(FULL))
        self.assertEqual(v["whole.ready"].status, "pass", v["whole.ready"].message)
        rep = v["whole.arm"].report()
        self.assertIn("all 2 movable joints are bound", rep)
        self.assertIn("imu (12 ms worst age) is fresh enough for ctl (20 ms)", rep)
        self.assertIn("faster commands are not seen", rep)  # 200 Hz controller, 50 Hz servos: a note, not a failure
        self.assertIn("mass 0.35 kg within the 1 kg budget", rep)

    def test_stale_sensor_fails(self):
        v = values(model(FULL, sensor_rate="50 Hz", max_age="15 ms"))  # 20 ms + 2 ms > 15 ms
        self.assertEqual(v["whole.ready"].status, "fail")
        self.assertIn("on_stale would run constantly", v["whole.ready"].message)

    def test_mass_budget(self):
        v = values(model(FULL.replace("mass_budget: 1 kg", "mass_budget: 300 g")))
        self.assertEqual(v["whole.ready"].status, "fail")
        self.assertIn("over its 0.3 kg budget", v["whole.ready"].message)

    def test_missing_pieces_are_unknown(self):
        v = values(model('sys.robot(name: "bare", mechanics: m.arm)'))
        self.assertEqual(v["whole.ready"].status, "unknown")
        self.assertIn("no devices", v["whole.ready"].message)

    def test_branching_robots_bind_by_branch_and_joint(self):
        src = wrap("""frame body;
export @mechanics module m {
    import std.mechanics as mech;
    import std.kinematics as kin;
    export const legs = kin.tree(base: body, branches: [
        kin.branch("left", mount: [0 mm, 40 mm, 0 mm], joints: [mech.revolute("hip", axis: "z", offset: [0 mm, 0 mm, 0 mm],
                   lower: -60 deg, upper: 60 deg)], tool: [50 mm, 0 mm, 0 mm]),
        kin.branch("right", mount: [0 mm, -40 mm, 0 mm], joints: [mech.revolute("hip", axis: "z", offset: [0 mm, 0 mm, 0 mm],
                   lower: -60 deg, upper: 60 deg)], tool: [50 mm, 0 mm, 0 mm])]);
}
export @device module hw {
    import std.driver as drv;
    import std.device as device;
    const servo = drv.pwm_servo(name: "SG90", pulse: [500 us, 2500 us], range: [-90 deg, 90 deg], rate: 50 Hz);
    export const system = device.system(robot: m.legs, bindings: [
        device.bind(joint: "left.hip", actuator: servo, channel: 0, zero: 0 deg),
        device.bind(joint: "right.hip", actuator: servo, channel: 1, zero: 0 deg)],
        faults: device.fault_policy(disconnected: "stop", stale: "hold", rejected: "hold", driver_error: "stop"));
}""")
        self.assertEqual([b.joint for b in values(src)["hw.system"].bindings], ["left.hip", "right.hip"])

    def test_types(self):
        self.assertEqual(check_text(model('sys.robot(name: "x", mechanics: m.arm, sensors: [ctl.artifact])')).diags.codes(),
                         ["TYPE_MISMATCH"])


if __name__ == "__main__":
    unittest.main()
