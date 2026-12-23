"""Underwater vehicles (roadmap item 122c): buoyancy and righting from the CAD hull, drag from its frontal area,
and thruster allocation with uncontrollable motions and saturation named, against hand calculations."""

import math
import unittest

from helpers import check_text, values, wrap

from daponte import std_cad

RHO, G = 998.2, 9.80665
T45 = "0.7071067811865476"


def model(body: str = "", mass: str = "8 kg", com: str = "[0 mm, 0 mm, -30 mm]") -> str:
    th = ",\n        ".join(
        f"sea.thruster(at: [{x} mm, {y} mm, 0 mm], direction: [{dx}, {dy}, 0], max: 20 N)"
        for x, y, dx, dy in ((120, 80, T45, f"-{T45}"), (120, -80, T45, T45), (-120, 80, T45, T45), (-120, -80, T45, f"-{T45}")))
    return wrap(f"""export @cad module parts {{
    import std.cad as cad;
    export const hull = cad.box(size: [300 mm, 200 mm, 150 mm]);
}}
module rov {{
    import std.marine as sea;
    export const vehicle = sea.vehicle(name: "bench ROV", hull: parts.hull, mass: {mass}, com: {com}, cd: 0.9);
    export const thrusters = [{th},
        sea.thruster(at: [0 mm, 90 mm, 0 mm], direction: [0, 0, 1], max: 20 N),
        sea.thruster(at: [0 mm, -90 mm, 0 mm], direction: [0, 0, 1], max: 20 N)];
    {body}
}}""")


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Marine(unittest.TestCase):
    def test_buoyancy_and_righting(self):
        v = values(model("export const net = vehicle.net_buoyancy;"))
        buoy = RHO * G * 0.3 * 0.2 * 0.15
        self.assertAlmostEqual(v["rov.net"].n, buoy - 8 * G, places=6)
        self.assertIn("self-righting", v["rov.vehicle"].report())
        unstable = values(model(com="[0 mm, 0 mm, 30 mm]"))["rov.vehicle"]
        self.assertIn("NOT self-righting", unstable.report())

    def test_allocation_names_what_it_cannot_do(self):
        low = values(model("export const go = sea.allocate(vehicle, thrusters, force: [20 N, 0 N, 0 N]);"))["rov.go"]
        self.assertEqual(low.status, "fail")  # thrusters 30 mm above the centre of gravity also pitch it
        self.assertIn("pitch +0.599 N m", low.message)  # 20 N x 30 mm, less what surge gives up
        v = values(model(com="[0 mm, 0 mm, 0 mm]", body="export const go = sea.allocate(vehicle, thrusters, force: [20 N, 0 N, 0 N]);\n"
                         "    export const hard = sea.allocate(vehicle, thrusters, force: [70 N, 0 N, 0 N]);\n"
                         "    export const nose = sea.allocate(vehicle, thrusters, force: [0 N, 0 N, 0 N], "
                         "moment: [0 [N*m], 1 [N*m], 0 [N*m]]);"))  # centre of gravity in the thruster plane
        self.assertEqual(v["rov.go"].status, "pass", v["rov.go"].message)
        self.assertIn("cannot produce: pitch", v["rov.go"].message)
        self.assertEqual(v["rov.hard"].status, "fail")
        self.assertIn("would need", v["rov.hard"].message)
        self.assertEqual(v["rov.nose"].status, "fail")  # pitch is the motion these thrusters cannot make

    def test_top_speed_where_thrust_meets_drag(self):
        v = values(model("export const top = sea.top_speed(vehicle, thrusters);"))
        thrust = 4 * 20 * math.sqrt(0.5)
        drag_per_v2 = 0.5 * RHO * 0.9 * 0.2 * 0.15
        self.assertAlmostEqual(v["rov.top"].n, math.sqrt(thrust / drag_per_v2), delta=0.01)

    def test_inputs(self):
        self.assertEqual(check_text(model('const x = sea.allocate(vehicle, thrusters, force: [20 N, 0 N]);')).diags.codes(),
                         ["TYPE_MISMATCH"])


if __name__ == "__main__":
    unittest.main()
