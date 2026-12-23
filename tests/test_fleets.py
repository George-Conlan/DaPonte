"""Fleets of mobile robots (roadmap item 165). Checked against hand calculations and against itself done another
way: the charging time against a numeric integration of the charger's power; a single delivery on an open floor
against distance over speed and power times time; every event's energy against its own duration; the exact
planner against greedy and against randomly drawn plans; and the sizing formula against a simulation of the fleet
it recommends, and of one unit fewer."""

import math
import random
import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import std_fleet as F

FLOOR = """frame floor;
@navigate module w {
    import std.map as map;
    import std.navigate as nav;
    import std.fleet as fleet;
    const hall = map.grid(frame: floor, resolution: 250 mm, size: [40 m, 20 m], revision: "t1");
    const base = nav.base(name: "amr", wheel_radius: 75 mm, track: 450 mm, max_speed: 1 [m/s],
                          max_turn: 90 [deg/s], footprint: 300 mm, localization: "test");
    export const amr = fleet.robot(base: base, battery: BATTERY, drive_power: 100 W, idle_power: 20 W,
                                   charge_power: 200 W);
    const dock = fleet.dock("dock", at: point(1 m, 1 m, 0 m, frame: floor), chargers: CHARGERS);
    const far_dock = fleet.dock("far_dock", at: point(39 m, 19 m, 0 m, frame: floor));
    const a = fleet.station("a", at: point(11 m, 1 m, 0 m, frame: floor));
    const b = fleet.station("b", at: point(11 m, 6 m, 0 m, frame: floor));
    const c = fleet.station("c", at: point(29 m, 14 m, 0 m, frame: floor));
    const d = fleet.station("d", at: point(35 m, 19 m, 0 m, frame: floor));
    BODY
}"""


def src(body, battery="100 [W*h]", chargers="1"):
    return wrap(FLOOR.replace("BODY", body).replace("BATTERY", battery).replace("CHARGERS", chargers))


def codes(text):
    r = check_text(text)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


def plan(units, jobs, places="dock, a, b", method="exact", battery="100 [W*h]", chargers="1", extra=""):
    v = values(src(f"export const p = fleet.plan(hall, places: [{places}], units: [{units}], jobs: [{jobs}], "
                   f'method: "{method}");\nexport const ok = fleet.check(p);' + extra, battery, chargers))
    return v["w.p"], v["w.ok"], v


class Charging(unittest.TestCase):
    def test_against_integration(self):
        R = F.RobotModel(None, 100 * 3600, 100, 20, 200, 0.2, 0.9)
        for s0, s1 in ((0.1, 0.5), (0.2, 0.9), (0.85, 0.97), (0.0, 0.99)):
            e, t, dt = s0 * R.capacity, 0.0, 0.05
            while e < s1 * R.capacity:
                s = e / R.capacity
                e += (R.charge if s < 0.8 else R.charge * (1 - s) / 0.2) * dt
                t += dt
            self.assertAlmostEqual(R.charge_time(s0, s1), t, delta=0.002 * t + 0.1)
        self.assertAlmostEqual(R.charge_time(0.2, 0.8), 0.6 * 100 * 3600 / 200, places=9)  # 18 min, constant power


class OneDelivery(unittest.TestCase):
    def test_by_hand(self):
        p, ok, _ = plan('fleet.unit("r", amr, at: "dock", charge: 0.9)',
                        'fleet.job("j", from: "a", to: "b", handling: 20 s, due: 2 min)')
        self.assertEqual(ok.status, "pass", ok.message)
        tl = p.timelines["r"]
        # dock (1, 1) -> a (11, 1): 10 m; a -> b (11, 6): 5 m; b -> dock: sqrt(10^2 + 5^2) m; at 1 m/s
        legs = [(e["kind"], round(e["end"] - e["start"], 6)) for e in tl]
        self.assertEqual(legs[:5], [("to pickup", 10.0), ("load", 20.0), ("carry", 5.0), ("deliver", 20.0),
                                    ("to dock", round(math.hypot(10, 5), 6))])
        self.assertAlmostEqual(p.makespan, 55.0, places=6)
        used = (10 + 5 + math.hypot(10, 5)) * 100 + 40 * 20  # driving at 100 W, loading and unloading at 20 W
        before_charge = sum(e["energy"] for e in tl if e["kind"] != "charge")
        self.assertAlmostEqual(before_charge, used, places=6)

    def test_every_event_draws_power_for_its_time(self):
        p, ok, _ = plan('fleet.unit("r1", amr, at: "dock", charge: 0.25), fleet.unit("r2", amr, at: "dock", '
                        'charge: 0.9)', 'fleet.job("j1", from: "a", to: "b"), fleet.job("j2", from: "b", to: "a"), '
                        'fleet.job("j3", from: "a", to: "b", ready: 3 min)', battery="2 [W*h]")
        for name, tl in p.timelines.items():
            t = 0.0
            for e in tl:
                self.assertGreaterEqual(e["start"], t - 1e-9)  # a unit does one thing at a time
                t = e["end"]
                dur = e["end"] - e["start"]
                if e["kind"] in ("to pickup", "carry", "to dock", "return"):
                    self.assertAlmostEqual(e["energy"], dur * 100, places=6)
                elif e["kind"] != "charge":
                    self.assertAlmostEqual(e["energy"], dur * 20, places=6)
        self.assertEqual(ok.status, "pass", ok.message)


class Batteries(unittest.TestCase):
    def test_charges_before_a_job_it_cannot_finish(self):
        # 2 Wh: a 25 % start leaves too little above the 20 % reserve for the trip and the way back
        p, ok, _ = plan('fleet.unit("r", amr, at: "dock", charge: 0.25)', 'fleet.job("j", from: "a", to: "b")',
                        battery="2 [W*h]")
        kinds = [e["kind"] for e in p.timelines["r"]]
        self.assertLess(kinds.index("charge"), kinds.index("to pickup"))
        self.assertEqual(ok.status, "pass", ok.message)

    def test_one_charger_is_shared(self):
        p, ok, _ = plan('fleet.unit("r1", amr, at: "dock", charge: 0.21), fleet.unit("r2", amr, at: "dock", '
                        'charge: 0.21)', 'fleet.job("j1", from: "a", to: "b"), fleet.job("j2", from: "b", to: "a")',
                        battery="2 [W*h]")
        spans = sorted((e["start"], e["end"]) for tl in p.timelines.values() for e in tl if e["kind"] == "charge"
                       and e["at"] == "dock")
        for (s1, e1), (s2, _) in zip(spans, spans[1:]):
            self.assertGreaterEqual(s2, e1 - 1e-9)  # never two at once on one charger
        self.assertTrue(any(e["kind"] == "queue" for tl in p.timelines.values() for e in tl))
        # queueing behind the other for the one charger drains the second below its reserve: the check says so
        self.assertEqual(ok.status, "fail", ok.message)
        self.assertIn("✗ r2: lowest charge", ok.message)
        self.assertIn("at most 1 of 1 chargers", ok.message)
        p2, ok2, _ = plan('fleet.unit("r1", amr, at: "dock", charge: 0.21), fleet.unit("r2", amr, at: "dock", '
                          'charge: 0.21)', 'fleet.job("j1", from: "a", to: "b"), fleet.job("j2", from: "b", to: "a")',
                          battery="2 [W*h]", chargers="2")
        self.assertFalse(any(e["kind"] == "queue" for tl in p2.timelines.values() for e in tl))
        self.assertEqual(ok2.status, "pass", ok2.message)  # a second charger: nobody queues
        self.assertLess(p2.makespan, p.makespan)

    def test_late_is_a_fail(self):
        _, ok, _ = plan('fleet.unit("r", amr, at: "dock", charge: 0.9)',
                        'fleet.job("j", from: "a", to: "b", due: 30 s)')
        self.assertEqual(ok.status, "fail")
        self.assertIn("due 30 s", ok.message)


class Planning(unittest.TestCase):
    PLACES = "dock, far_dock, a, b, c, d"

    def test_each_takes_the_job_near_it(self):
        p, ok, _ = plan('fleet.unit("near", amr, at: "dock"), fleet.unit("far", amr, at: "far_dock")',
                        'fleet.job("x", from: "a", to: "b"), fleet.job("y", from: "d", to: "c")', self.PLACES)
        done_by = {e["job"]: u for u, tl in p.timelines.items() for e in tl if e["kind"] == "deliver"}
        self.assertEqual(done_by, {"x": "near", "y": "far"})

    def test_exact_is_never_worse(self):
        rng = random.Random(5)
        st = ["a", "b", "c", "d"]
        for trial in range(4):
            jobs = []
            for k in range(5):
                f, t = rng.sample(st, 2)
                jobs.append(f'fleet.job("j{k}", from: "{f}", to: "{t}", due: {rng.randint(1, 6)} min)')
            units = 'fleet.unit("u1", amr, at: "dock"), fleet.unit("u2", amr, at: "far_dock", charge: 0.6)'
            ex, _, v = plan(units, ", ".join(jobs), self.PLACES)
            gr, _, _ = plan(units, ", ".join(jobs), self.PLACES, method="greedy")
            key = F.score(ex.jobs, ex.timelines)
            self.assertLessEqual(key, F.score(gr.jobs, gr.timelines))
            # and no plan drawn at random beats it
            sim = F.Sim(world_of(ex), {j.name: j for j in ex.jobs}, True)
            names = [j.name for j in ex.jobs]
            for _ in range(60):
                rng.shuffle(names)
                cut = rng.randint(0, len(names))
                tl = sim.run({"u1": names[:cut], "u2": names[cut:]})
                self.assertLessEqual(key, F.score(ex.jobs, tl))


def world_of(p):
    """The plan's own places and distances, to run other assignments through the same simulator."""
    w = F.World.__new__(F.World)
    w.places, w.units, w.d = p.places, p.units, p.dist
    w.docks = [x for x in p.places.values() if x.dock]
    return w


class Sizing(unittest.TestCase):
    def test_formula_by_hand(self):
        v = values(src('export const s = fleet.size(hall, amr, dock: dock, from: a, to: c, rate: 40 / 1 h, '
                       'handling: 15 s);', battery="10 [W*h]"))
        s = v["w.s"]
        # dock (1, 1), a (11, 1), c (29, 14), at 1 m/s; straight lines, which A* on an open floor matches
        ac, cd, da = math.hypot(18, 13), math.hypot(28, 13), 10.0
        cycle = 2 * ac + 2 * 15
        e_cycle = 2 * ac * 100 + 2 * 15 * 20
        usable = 0.7 * 10 * 3600 - cd * 100
        t_charge = 0.6 * 10 * 3600 / 200 + (0.2 * 10 * 3600 / 200) * math.log(0.2 / 0.1) + (cd + da - ac)
        busy = {n: (cycle + t_charge * (e_cycle + 20 * (n * 90 - cycle)) / usable) / (n * 90) for n in (1, 2)}
        self.assertGreater(busy[1], 1.0)  # one unit cannot: a job every 90 s takes more than 90 s with charging
        self.assertAlmostEqual(s.cycle, cycle, delta=0.05)  # A* on a 250 mm grid against the straight line
        self.assertEqual(s.n, 2)
        self.assertAlmostEqual(s.util, busy[2], delta=0.002)

    def test_the_fleet_it_sizes_keeps_up(self):
        # the plan's simulator agrees with the formula on both sides of the line: at 30 jobs an hour one unit
        # keeps up; at 40 an hour it needs two, and one alone falls behind
        for rate, every, count in ((30, 120, 30), (40, 90, 40)):
            v = values(src(f'export const s = fleet.size(hall, amr, dock: dock, from: a, to: c, rate: {rate} / 1 h, '
                           'handling: 15 s);', battery="10 [W*h]"))
            n = v["w.s"].n
            self.assertEqual(n, 1 if rate == 30 else 2)
            jobs = ", ".join(f'fleet.job("j{k}", from: "a", to: "c", handling: 15 s, ready: {every * k} s, '
                             f'due: {every * k + 240} s)' for k in range(count))

            def late(units):
                us = ", ".join(f'fleet.unit("u{k}", amr, at: "dock", charge: 0.9)' for k in range(units))
                p, _, _ = plan(us, jobs, "dock, a, c", method="greedy", battery="10 [W*h]")
                return p.lateness

            self.assertEqual(late(n), 0.0, rate)
            if n > 1:
                self.assertGreater(late(n - 1), 0.0)


class Refusals(unittest.TestCase):
    def test_codes(self):
        self.assertIn("FLEET_INVALID", codes(src('export const p = fleet.plan(hall, places: [dock, a], units: '
                                                 '[fleet.unit("r", amr, at: "dock")], jobs: [fleet.job("j", from: '
                                                 '"a", to: "nowhere")]);')))
        self.assertIn("FLEET_INVALID", codes(src('export const p = fleet.plan(hall, places: [a, b], units: '
                                                 '[fleet.unit("r", amr, at: "a")], jobs: [fleet.job("j", from: '
                                                 '"a", to: "b")]);')))
        eight = ", ".join(f'fleet.job("j{k}", from: "a", to: "b")' for k in range(8))
        self.assertIn("FLEET_INVALID", codes(src(f'export const p = fleet.plan(hall, places: [dock, a, b], units: '
                                                 f'[fleet.unit("r", amr, at: "dock")], jobs: [{eight}], '
                                                 'method: "exact");')))
        self.assertIn("TYPE_MISMATCH", codes(src('export const s = fleet.size(hall, amr, dock: dock, from: a, '
                                                 'to: b, rate: 30 W);')))


if __name__ == "__main__":
    unittest.main()
