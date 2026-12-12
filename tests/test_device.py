"""@device with std.driver and std.device (roadmap item 76; spec 11.4): actuator interfaces, bindings
checked against the robot, explicit fault responses with no generic default, and joint values turned into
raw driver commands or an explicit rejection. Nothing here touches hardware."""

import unittest

from helpers import check_text, evaluate, values, wrap


def model(body: str = "", shoulder: str = 'device.bind(joint: "shoulder", actuator: mg996r, channel: 0, zero: 0 deg)',
          policy: str = 'disconnected: "stop", stale: "hold", rejected: "hold", driver_error: "stop"',
          elbow_limits: str = "lower: -80 deg, upper: 80 deg") -> str:
    return wrap(f"""frame base;
@mechanics module m {{
    import std.mechanics as mech;
    export const arm = mech.chain(base: base, joints: [
        mech.revolute("shoulder", axis: "z", offset: [0 mm, 0 mm, 0 mm], lower: -90 deg, upper: 90 deg),
        mech.revolute("elbow", axis: "y", offset: [200 mm, 0 mm, 0 mm], {elbow_limits})
    ], tool: [150 mm, 0 mm, 0 mm]);
}}
@device module bus {{
    import std.driver as drv;
    import std.device as device;
    export const mg996r = drv.pwm_servo(name: "MG996R", pulse: [500 us, 2500 us], range: [-90 deg, 90 deg],
                                        rate: 50 Hz, max_speed: 300 [deg/s]);
    export const xl430 = drv.bus_servo(name: "XL430", protocol: "dynamixel2", resolution: 4096,
                                       range: [0 deg, 360 deg], rate: 100 Hz);
    export const shoulder = {shoulder};
    export const elbow = device.bind(joint: "elbow", actuator: xl430, channel: 2, zero: 180 deg, direction: -1);
    export const faults = device.fault_policy({policy});
    export const system = device.system(robot: m.arm, bindings: [shoulder, elbow], faults: faults);
    {body}
}}""")


def codes(src: str) -> list:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


class Devices(unittest.TestCase):
    def test_commands_are_driver_native(self):
        v = values(model("export const cmd = device.command(system, [45 deg, 90 deg]);"))
        cmd = v["bus.cmd"]
        self.assertTrue(cmd.ok)
        (_, _, _, pulse, pu), (_, _, ch, ticks, tu) = cmd.value.rows
        self.assertAlmostEqual(pulse, 2000.0)  # 45 deg of -90..90 -> 3/4 of 500..2500 us
        self.assertEqual(pu, "us")
        self.assertEqual((ch, ticks, tu), (2, round(90 / 360 * 4095), "ticks"))  # -90 + 180 = 90 deg on the XL430
        self.assertIn("calibrate: zero offset (no feedback)", v["bus.mg996r"].report())
        self.assertIn("on stale: hold (keep the last accepted command)", v["bus.system"].report())

    def test_out_of_range_command_is_an_explicit_rejection(self):
        v = values(model("export const cmd = device.command(system, [95 deg, 0 deg]);"))
        self.assertFalse(v["bus.cmd"].ok)
        self.assertIn("rejected; response: hold", v["bus.cmd"].value)

    def test_every_event_needs_its_own_response(self):
        r = check_text(model(policy='disconnected: "stop", stale: "hold", rejected: "hold"'))
        self.assertTrue(r.diags.codes())  # driver_error has no response: there is no generic default
        self.assertIn("driver_error", "\n".join(d.render() for d in r.diags))
        self.assertEqual(check_text(model(policy='disconnected: "hold", stale: "hold", rejected: "hold", '
                                                 'driver_error: "stop"')).diags.codes(), ["DEVICE_FAULT_POLICY_INVALID"])

    def test_bindings_are_checked_against_the_robot(self):
        self.assertEqual(codes(model(shoulder='device.bind(joint: "wrist", actuator: mg996r, channel: 0, zero: 0 deg)')),
                         ["DEVICE_BINDING_INVALID"])
        self.assertEqual(codes(model(shoulder='device.bind(joint: "shoulder", actuator: xl430, channel: 2, '
                                              'zero: 180 deg)')), ["DEVICE_CHANNEL_CONFLICT"])
        self.assertEqual(codes(model(shoulder='device.bind(joint: "shoulder", actuator: mg996r, channel: 0, '
                                              'zero: 10 deg)')), ["DEVICE_LIMIT_MISMATCH"])
        self.assertEqual(codes(model(elbow_limits="lower: -80 deg, upper: 190 deg")), ["DEVICE_LIMIT_MISMATCH"])

    def test_every_movable_joint_is_bound(self):
        src = model().replace("bindings: [shoulder, elbow]", "bindings: [shoulder]")
        r = check_text(src)
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["DEVICE_BINDING_INVALID"])
        self.assertIn("no actuator is bound to elbow", r.diags.items[0].message)

    def test_direction_is_plus_or_minus_one(self):
        self.assertEqual(check_text(model(shoulder='device.bind(joint: "shoulder", actuator: mg996r, channel: 0, '
                                                   'zero: 0 deg, direction: 2)')).diags.codes(), ["TYPE_MISMATCH"])

    def test_only_device_modules_import_drivers(self):
        r = check_text(wrap("@mechanics module m { import std.driver as drv; }"))
        self.assertEqual(r.diags.codes(), ["DOMAIN_CAPABILITY_REQUIRED"])


if __name__ == "__main__":
    unittest.main()
