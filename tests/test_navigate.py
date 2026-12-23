"""@navigate with std.map and std.navigate (roadmap item 69; spec 9.7): occupancy maps, footprint-inflated
routes whose limits are stated, and a simulated differential-drive base following them."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap


def model(body: str, footprint: str = "150 mm", wall: str = "[0.2 m, 2.2 m]") -> str:
    return wrap(f"""frame lab;
frame other;
@navigate module rover {{
    import std.map as map;
    import std.navigate as nav;
    // a wall across the room with a gap at the top
    export const floor = map.grid(frame: lab, resolution: 50 mm, size: [4 m, 3 m], revision: "lab-2026-11",
        obstacles: [map.box(center: point(2 m, 1.1 m, 0 m, frame: lab), size: {wall})]);
    export const base = nav.base(name: "rover", wheel_radius: 40 mm, track: 200 mm, max_speed: 0.4 [m/s],
                                 max_turn: 120 [deg/s], footprint: {footprint}, localization: "wheel odometry, 2% drift");
    {body}
}}""")


ROUTE = ("export const r = nav.route(floor, base, start: point(0.5 m, 0.5 m, 0 m, frame: lab), "
         "goal: point(3.5 m, 0.5 m, 0 m, frame: lab));")


class Navigate(unittest.TestCase):
    def test_route_goes_around_the_wall(self):
        v = values(model(ROUTE))
        r = v["rover.r"]
        self.assertTrue(r.ok, r.value)
        route = r.value
        self.assertGreater(max(p[1] for p in route.waypoints), 2.2 + 0.15 - 0.06)  # passes above the wall
        self.assertGreater(route.length, 3.0)
        self.assertGreaterEqual(route.clearance, 0.15 - 0.05)  # keeps the footprint off the wall (one cell)
        self.assertIn("map lab-2026-11", route.report())
        self.assertIn("localization: wheel odometry, 2% drift", route.report())

    def test_a_wide_base_finds_no_route_on_this_map(self):
        v = values(model(ROUTE, footprint="400 mm"))
        r = v["rover.r"]
        self.assertFalse(r.ok)
        self.assertIn("no route on map lab-2026-11 at 50 mm resolution", r.value)
        self.assertIn("could be missed", r.value)

    def test_start_inside_an_obstacle(self):
        v = values(model("export const r = nav.route(floor, base, start: point(2 m, 1 m, 0 m, frame: lab), "
                         "goal: point(3.5 m, 0.5 m, 0 m, frame: lab));"))
        self.assertIn("cannot stand there", v["rover.r"].value)

    def test_driving_the_route(self):
        from daponte.std_navigate import drive
        v = values(model(ROUTE + " export const t = match r { ok(route) => nav.drive(route, base).time, "
                                 "err(why) => 0 s };"))
        route, base = v["rover.r"].value, v["rover.base"]
        run = drive(route, base)
        self.assertAlmostEqual(v["rover.t"].n, run.time)
        self.assertLess(run.final_error, 0.03)
        self.assertGreater(run.time, route.length / 0.4)  # never faster than max speed

    def test_frames_are_checked(self):
        r = check_text(model("const r = nav.route(floor, base, start: point(0.5 m, 0.5 m, 0 m, frame: other), "
                             "goal: point(3.5 m, 0.5 m, 0 m, frame: lab));"))
        self.assertEqual(r.diags.codes(), ["FRAME_MISMATCH"])

    def test_inputs_are_checked(self):
        r = check_text(model("", footprint="0 mm"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["NAV_INVALID"])


if __name__ == "__main__":
    unittest.main()
