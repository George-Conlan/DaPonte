"""A wire map for the CAD (roadmap item 177i): `cad.tube` (a round section along straight runs and bends), a point
and a direction of a placed part (`asm.point`, `asm.direction`), parts made by a program added to an assembly
(`asm.group`), `Assembly` as a type a function takes, and std.wiring, written in Da Ponte: wire by the reel, ports,
squared routes, the harness as solids and the cut list. Skipped without CadQuery."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import std_cad

RIG = """import std.cad as cad;
import std.assembly as asm;
import std.wiring as wiring;
const plate = cad.box(size: [200 mm, 120 mm, 4 mm]);
const block = cad.box(size: [30 mm, 20 mm, 20 mm]);
const base = asm.place(plate, id: "plate", at: [0 mm, 0 mm, -2 mm]);
const servo = asm.place(block, id: "servo", at: [-70 mm, 30 mm, 10 mm]);
const board = asm.place(block, id: "board", at: [70 mm, -30 mm, 10 mm], rotate: 90 deg);
export const robot = asm.assembly([base, servo, board]);
const plug = wiring.port(robot, part: "servo", name: "servo lead", at: [15 mm, 0 mm, 0 mm], out: [1, 0, 0]);
const pin = wiring.port(robot, part: "board", name: "board pin 5", at: [0 mm, 10 mm, 0 mm], out: [0, 1, 0]);
"""


def rig(body: str) -> str:
    return wrap("export @cad module rig {\n" + RIG + body + "\n}")


def cad(body: str) -> str:
    return wrap("export @cad module parts {\nimport std.cad as cad;\nimport std.assembly as asm;\n" + body + "\n}")


def failure(src: str) -> tuple:
    """(code, message) of the first diagnostic, checking and then evaluating."""
    r = check_text(src)
    if r.ok:
        evaluate(r)
    d = r.diags.items[0]
    return d.code, d.message


def mm(points) -> list:
    return [tuple(round(c.n * 1000, 3) for c in p) for p in points]


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Tubes(unittest.TestCase):
    PATH = "[[0 mm, 0 mm, 0 mm], [100 mm, 0 mm, 0 mm], [100 mm, 60 mm, 0 mm], [100 mm, 60 mm, 40 mm]]"

    def test_a_tube_is_straight_runs_and_bends_of_one_radius(self):
        v = values(cad(f"export const t = cad.tube(path: {self.PATH}, diameter: 3 mm, bend: 8 mm);"))
        solid = v["parts.t"].shape.val()
        # two right-angle bends: each replaces 2 x 8 mm of straight tube by a quarter circle of radius 8 mm
        length = 100 + 60 + 40 - 2 * (2 * 8 - math.pi * 8 / 2)
        self.assertAlmostEqual(solid.Volume(), math.pi * 1.5 ** 2 * length, places=6)
        self.assertEqual(sorted({f.geomType() for f in solid.Faces()}), ["CYLINDER", "PLANE", "TORUS"])

    def test_the_bend_is_twice_the_diameter_unless_given(self):
        v = values(cad(f"export const t = cad.tube(path: {self.PATH}, diameter: 3 mm);"))
        length = 100 + 60 + 40 - 2 * (2 * 6 - math.pi * 6 / 2)
        self.assertAlmostEqual(v["parts.t"].shape.val().Volume(), math.pi * 1.5 ** 2 * length, places=6)

    def test_a_point_the_path_runs_straight_through_adds_nothing(self):
        straight = "[[0 mm, 0 mm, 0 mm], [50 mm, 0 mm, 0 mm], [100 mm, 0 mm, 0 mm]]"
        v = values(cad(f"export const t = cad.tube(path: {straight}, diameter: 2 mm);"))
        self.assertAlmostEqual(v["parts.t"].shape.val().Volume(), math.pi * 100, places=6)

    def test_a_run_too_short_for_its_bends_is_refused(self):
        short = "[[0 mm, 0 mm, 0 mm], [20 mm, 0 mm, 0 mm], [20 mm, 10 mm, 0 mm], [60 mm, 10 mm, 0 mm]]"
        code, message = failure(cad(f"export const t = cad.tube(path: {short}, diameter: 2 mm, bend: 8 mm);"))
        self.assertEqual(code, "CAD_INVALID")
        self.assertIn("the run from point 2 to point 3 is 10 mm long, too short for its bends of radius 8 mm", message)

    def test_a_path_that_doubles_back_is_refused(self):
        back = "[[0 mm, 0 mm, 0 mm], [50 mm, 0 mm, 0 mm], [10 mm, 0 mm, 0 mm]]"
        code, message = failure(cad(f"export const t = cad.tube(path: {back}, diameter: 2 mm);"))
        self.assertEqual((code, message), ("CAD_INVALID", "the tube's path doubles back at point 2"))

    def test_a_bend_tighter_than_the_tube_is_refused(self):
        code, message = failure(cad(f"export const t = cad.tube(path: {self.PATH}, diameter: 10 mm, bend: 4 mm);"))
        self.assertEqual(code, "CAD_INVALID")
        self.assertIn("cannot bend more tightly than 5 mm", message)


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class PlacedPoints(unittest.TestCase):
    PARTS = ("const block = cad.box(size: [40 mm, 20 mm, 10 mm]);\n"
             "const a = asm.place(block, id: \"bar\", at: [100 mm, 0 mm, 0 mm], rotate: 90 deg);\n"
             "export const rig = asm.assembly([a]);\n")

    def test_a_point_and_a_direction_go_where_the_part_went(self):
        v = values(cad(self.PARTS + "export const end = asm.point(rig, of: \"bar\", at: [20 mm, 0 mm, 5 mm]);\n"
                       "export const way = asm.direction(rig, of: \"bar\", along: [1, 0, 0]);"))
        self.assertEqual(mm([v["parts.end"]]), [(100.0, 20.0, 5.0)])  # turned a quarter about Z, then moved
        self.assertEqual([round(q.n, 9) for q in v["parts.way"]], [0.0, 1.0, 0.0])

    def test_they_follow_a_moved_assembly(self):
        v = values(cad(self.PARTS + "const moved = asm.move(rig, by: [0 mm, 0 mm, 50 mm]);\n"
                       "export const end = asm.point(moved, of: \"bar\", at: [20 mm, 0 mm, 5 mm]);"))
        self.assertEqual(mm([v["parts.end"]]), [(100.0, 20.0, 55.0)])

    def test_an_instance_the_assembly_does_not_have_is_caught_before_running(self):
        r = check_text(cad(self.PARTS + "export const end = asm.point(rig, of: \"beam\", at: [0 mm, 0 mm, 0 mm]);"))
        self.assertEqual([(d.code, d.message) for d in r.diags.items],
                         [("ASSEMBLY_ID_UNKNOWN", "the assembly has no instance 'beam'")])

    def test_a_function_takes_an_assembly(self):
        src = cad(self.PARTS + "fn top(a: Assembly, part: Text) -> Length = asm.point(a, of: part, at: [0 mm, 0 mm, 5 mm])[2];\n"
                  "export const z = top(rig, \"bar\");\nexport const missing = top(rig, \"beam\");")
        code, message = failure(src)  # which instances an assembly parameter has is known when the program runs
        self.assertEqual((code, message), ("ASSEMBLY_ID_UNKNOWN", "the assembly has no instance 'beam'"))
        v = values(src.replace("export const missing = top(rig, \"beam\");", ""))
        self.assertAlmostEqual(v["parts.z"].n, 0.005)

    def test_parts_made_by_a_program_are_grouped_under_numbered_ids(self):
        v = values(cad(self.PARTS + "const rod = cad.tube(path: [[0 mm, 0 mm, 40 mm], [50 mm, 0 mm, 40 mm]], diameter: 2 mm);\n"
                       "const rods = asm.group(parts: [rod, cad.translate(rod, z: 10 mm)], prefix: \"rod_\");\n"
                       "export const all = asm.merge([rig, rods]);"))
        self.assertEqual([i.id for i in v["parts.all"].instances], ["bar", "rod_1", "rod_2"])


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Wiring(unittest.TestCase):
    ROUTE = ("export const signal = wiring.route(\"servo signal\", wiring.hookup(22, \"yellow\"), from: plug, to: pin,\n"
             "                                   through: [[-20 mm, 30 mm, 25 mm]]);\n")

    def test_wire_by_its_gauge(self):
        v = values(rig("export const thin = wiring.hookup(22, \"red\");\nexport const soft = wiring.silicone(16, \"black\");"))
        self.assertAlmostEqual(v["rig.thin"].fields["copper"].n * 1e6, 0.3255, places=3)   # 22 AWG: 0.326 mm^2
        self.assertAlmostEqual(v["rig.thin"].fields["diameter"].n * 1e3, 1.56, places=2)   # sold as 1.6 mm
        self.assertAlmostEqual(v["rig.soft"].fields["copper"].n * 1e6, 1.309, places=3)    # 16 AWG: 1.31 mm^2
        self.assertEqual(v["rig.soft"].fields["insulation"], "silicone")

    def test_a_colour_wire_is_not_sold_in(self):
        code, message = failure(rig("export const w = wiring.hookup(22, \"teal\");"))
        self.assertEqual(code, "WIRING_INVALID")
        self.assertIn("not 'teal'", message)

    def test_a_route_leaves_each_port_straight_and_runs_square(self):
        v = values(rig(self.ROUTE))
        w = v["rig.signal"].fields
        points = mm(w["points"])
        self.assertEqual(points[0], (-55.0, 30.0, 10.0))   # the servo's lead, 15 mm along its x from its middle
        self.assertEqual(points[-1], (60.0, -30.0, 10.0))  # the board's pin: the board is turned a quarter
        self.assertEqual(points[1][1:], points[0][1:])     # out of the servo along x
        self.assertEqual(points[-2][1:], points[-1][1:])   # into the pin along x (the board's own y)
        for a, b in zip(points, points[1:]):               # every run along one axis
            self.assertEqual(sum(1 for i in range(3) if abs(a[i] - b[i]) > 1e-6), 1, (a, b))
        self.assertAlmostEqual(w["bend"].n, 3 * w["stock"].fields["diameter"].n)

    def test_its_length_is_the_solid_s(self):
        v = values(rig(self.ROUTE + "export const part = wiring.solid(signal);"))
        w = v["rig.signal"].fields
        radius = w["stock"].fields["diameter"].n * 1000 / 2
        volume = v["rig.part"].shape.val().Volume()
        self.assertAlmostEqual(w["length"].n * 1000, volume / (math.pi * radius ** 2), places=6)
        self.assertEqual(v["rig.part"].title, "servo signal")
        self.assertEqual(v["rig.part"].material.colour, "#E8C81E")

    def test_the_harness_joins_the_assembly(self):
        v = values(rig(self.ROUTE + "export const built = asm.merge([robot, wiring.harness([signal])]);\n"
                       "export const clear = asm.clear(built);"))
        self.assertEqual([i.id for i in v["rig.built"].instances], ["plate", "servo", "board", "wire_1"])
        self.assertTrue(v["rig.clear"])

    def test_a_wire_through_a_part_is_an_overlap(self):
        v = values(rig("const low = wiring.port_at(\"under\", at: [0 mm, 0 mm, -30 mm], out: [0, 0, 1]);\n"
                       "const high = wiring.port_at(\"over\", at: [0 mm, 0 mm, 30 mm], out: [0, 0, -1]);\n"
                       "const through = wiring.route(\"through the plate\", wiring.hookup(22, \"red\"), from: low, to: high);\n"
                       "export const built = asm.merge([robot, wiring.harness([through])]);\n"
                       "export const clear = asm.clear(built);"))
        self.assertFalse(v["rig.clear"])
        self.assertEqual([(a, b) for a, b, _ in v["rig.built"].overlaps], [("plate", "wire_1")])

    def test_the_cut_list_adds_slack_and_rounds_up(self):
        v = values(rig(self.ROUTE + "export const cut = wiring.cut_list([signal]);\n"
                       "export const exact = wiring.cut_list([signal], slack: 0);\nexport const all = wiring.total_length([signal]);"))
        self.assertAlmostEqual(v["rig.all"].n * 1000, 194.954, places=3)
        self.assertEqual(v["rig.cut"], "servo signal: 205 mm of 22 AWG yellow PVC, servo lead to board pin 5")
        self.assertEqual(v["rig.exact"], "servo signal: 195 mm of 22 AWG yellow PVC, servo lead to board pin 5")

    def test_a_bend_tighter_than_the_wire_folds_names_the_wire(self):
        code, message = failure(rig(self.ROUTE.replace("]]);", "]], bend: 0.5 mm);")))
        self.assertEqual((code, message), ("WIRING_INVALID", "a bend of 0.5 mm is tighter than servo signal can fold: it is 1.6 mm thick"))

    def test_a_short_jog_slopes_instead_of_two_bends(self):
        # the servo's lead is 4 mm above the plate: too little to drop by squarely with bends of 4.7 mm
        v = values(rig("const low = wiring.port_at(\"low\", at: [-60 mm, -40 mm, 1 mm], out: [1, 0, 0]);\n"
                       "export const w = wiring.route(\"w\", wiring.hookup(22, \"red\"), from: plug, to: low);"))
        points = mm(v["rig.w"].fields["points"])
        sloped = [(a, b) for a, b in zip(points, points[1:]) if sum(1 for i in range(3) if abs(a[i] - b[i]) > 1e-6) > 1]
        self.assertEqual(len(sloped), 1)  # the drop is taken up by one long run
        self.assertGreater(max(abs(sloped[0][0][i] - sloped[0][1][i]) for i in range(3)), 30)

    def test_the_order_of_the_axes_can_be_chosen(self):
        v = values(rig(self.ROUTE.replace("]]);", "]], order: \"zxy\");")))
        points = mm(v["rig.signal"].fields["points"])
        self.assertEqual(points[2], (points[1][0], points[1][1], 25.0))  # up first, then across



HARNESS = """import std.cad as cad;
import std.assembly as asm;
import std.wiring as wiring;
const plate = cad.box(size: [260 mm, 160 mm, 4 mm]);
const block = cad.box(size: [30 mm, 20 mm, 20 mm]);
const base = asm.place(plate, id: "plate", at: [0 mm, 0 mm, -2 mm]);
const s1 = asm.place(block, id: "servo_1", at: [-90 mm, 60 mm, 10 mm]);
const s2 = asm.place(block, id: "servo_2", at: [0 mm, 60 mm, 10 mm]);
const s3 = asm.place(block, id: "servo_3", at: [90 mm, 60 mm, 10 mm]);
const board = asm.place(block, id: "board", at: [-110 mm, -50 mm, 10 mm]);
export const robot = asm.assembly([base, s1, s2, s3, board]);
const spine = wiring.channel("spine", points: [[-100 mm, 0 mm, 0 mm], [100 mm, 0 mm, 0 mm]], face: [0, 0, 1]);
fn lead(robot: Assembly, part: Text) -> wiring.Port =
    wiring.port(robot, part: part, name: part + " lead", at: [0 mm, -10 mm, -6 mm], out: [0, -1, 0]);
fn pin(robot: Assembly, k: Int) -> wiring.Port =
    wiring.port(robot, part: "board", name: "pin " + text(k), at: [15 mm, 5 mm - k * 5 mm, -6 mm], out: [1, 0, 0]);
export const wires = wiring.comb([
    wiring.run("servo 1 signal", wiring.hookup(22, "yellow"), from: pin(robot, 1), to: lead(robot, "servo_1"), follows: [spine]),
    wiring.run("servo 2 signal", wiring.hookup(22, "yellow"), from: pin(robot, 2), to: lead(robot, "servo_2"), follows: [spine]),
    wiring.run("servo 3 signal", wiring.hookup(22, "orange"), from: pin(robot, 3), to: lead(robot, "servo_3"), follows: [spine]),
]);
export const built = asm.merge([robot, wiring.harness(wires)]);
"""


def segments(points):
    return list(zip(points, points[1:]))


def crosses(a, b) -> bool:
    """Whether two runs, each along one axis, pass through one another (seen from above, within a wire's thickness)."""
    (a0, a1), (b0, b1) = a, b
    def span(p, q, i): return (min(p[i], q[i]) - 0.7, max(p[i], q[i]) + 0.7)
    return all(span(a0, a1, i)[0] <= span(b0, b1, i)[1] and span(b0, b1, i)[0] <= span(a0, a1, i)[1] for i in range(2))


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Combing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = values(wrap("export @cad module rig {\n" + HARNESS + "\n}"))
        cls.paths = {w.fields["name"]: mm(w.fields["points"]) for w in cls.v["rig.wires"]}

    def test_wires_sharing_a_channel_lie_side_by_side(self):
        # in the channel (on the plate's top face, along x) each wire has a lane of its own, a wire's thickness
        # and 0.3 mm apart, centred on the channel's line, resting on the face
        lanes = {name: {p[1] for a, b in segments(pts) for p in (a, b) if abs(a[2] - 0.78) < 0.01 and abs(b[2] - 0.78) < 0.01
                        and abs(a[1] - b[1]) < 1e-6} for name, pts in self.paths.items()}
        self.assertEqual(lanes["servo 2 signal"], {0.0})
        self.assertEqual(lanes["servo 3 signal"], {-1.86})
        self.assertEqual(sorted(p[2] for p in self.paths["servo 2 signal"] if p[1] == 0.0), [0.78, 0.78])

    def test_no_wire_touches_another_or_a_part(self):
        self.assertEqual(self.v["rig.built"].overlaps, [])

    def test_no_wire_crosses_another(self):
        names = sorted(self.paths)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                for sa in segments(self.paths[a][1:-1]):
                    for sb in segments(self.paths[b][1:-1]):
                        self.assertFalse(crosses(sa, sb), (a, sa, b, sb))

    def test_wires_joining_from_one_side_turn_in_one_after_another(self):
        # the feeders from the board run up side by side, one lane apart, the pin nearest the channel innermost
        ups = {name: [a[0] for a, b in segments(pts) if a[0] == b[0] and b[1] - a[1] > 40 and a[1] < 0]
               for name, pts in self.paths.items()}
        self.assertEqual([round(ups[f"servo {k} signal"][0], 2) for k in (1, 2, 3)], [-88.76, -86.9, -85.04])

    def test_a_channel_must_lie_on_its_face(self):
        code, message = failure(wrap("export @cad module rig {\nimport std.wiring as wiring;\n"
                                     "const c = wiring.channel(\"c\", points: [[0 mm, 0 mm, 0 mm], [0 mm, 0 mm, 50 mm]], face: [0, 0, 1]);\n}"))
        self.assertEqual(code, "WIRING_INVALID")
        self.assertIn("square to the way the channel runs", message)



LEADS = HARNESS.replace('to: lead(robot, "servo_1"), follows: [spine])', 'to: lead(robot, "servo_1"), follows: [spine], lead: 150 mm)') \
    .replace('to: lead(robot, "servo_2"), follows: [spine])', 'to: lead(robot, "servo_2"), follows: [spine], lead: 150 mm)') \
    .replace('to: lead(robot, "servo_3"), follows: [spine])', 'to: lead(robot, "servo_3"), follows: [spine], lead: 150 mm, join: "solder")') \
    .replace("import std.wiring as wiring;", "import std.wiring as wiring;\nimport std.bom as bom;") \
    .replace("export const built = asm.merge([robot, wiring.harness(wires)]);",
             'const hub = wiring.wago("power", at: [40 mm, -50 mm, 4.05 mm], facing: [0, 1, 0], along: [1, 0, 0], poles: 3);\n'
             'const supply = wiring.port_at("supply", at: [125 mm, -15 mm, 4 mm], out: [-1, 0, 0]);\n'
             'export const feed = wiring.route("power feed", wiring.hookup(18, "red"), from: supply, to: hub.ports[0]);\n'
             'export const ports = hub.ports;\n'
             'export const built = asm.merge([robot, wiring.harness(wires + [feed], junctions: [hub])]);\n'
             'export const cut = wiring.cut_list(wires + [feed]);\n'
             'export const bill = bom.list(name: "harness", items: wiring.bill(wires + [feed], junctions: [hub]));')


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class LeadsAndSplices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v = values(wrap("export @cad module rig {\n" + LEADS + "\n}"))
        cls.wires = {w.fields["name"]: w.fields for w in cls.v["rig.wires"]}

    def test_a_lead_that_reaches_needs_no_splice(self):
        w = self.wires["servo 1 signal"]
        self.assertEqual(w["splices"], [])
        self.assertIn("servo 1 signal: the lead at servo_1 lead reaches (150 mm, 104 mm needed): coil the 46 mm over as a service loop",
                      self.v["rig.cut"])

    def test_a_shorter_lead_is_spliced_where_the_wire_runs_alone(self):
        w = self.wires["servo 2 signal"]
        [sp] = w["splices"]
        at = tuple(round(c.n * 1000, 2) for c in sp.fields["at"])
        self.assertEqual(at[0], 0.0)        # on the run down from the servo, not among the wires of the channel
        self.assertGreater(at[1], 3.0)
        self.assertAlmostEqual(sp.fields["coil"].n * 1000, 123.1, places=1)
        self.assertIn("servo 2 signal: 190 mm of 22 AWG yellow PVC, pin 2 to servo_2 lead, joined to the lead at servo_2 lead by "
                      "a WAGO 221-2411 (strip 11 mm); coil 123 mm of the lead at the device", self.v["rig.cut"])

    def test_a_soldered_splice_is_sleeved(self):
        [sp] = self.wires["servo 3 signal"]["splices"]
        self.assertEqual(sp.fields["kind"], "solder")
        self.assertIn("by solder under heat-shrink", self.v["rig.cut"])

    def test_splices_and_connectors_join_the_assembly_without_touching_anything(self):
        built = self.v["rig.built"]
        self.assertEqual([i.id for i in built.instances][5:],
                         ["wire_1", "wire_2", "wire_3", "wire_4", "splice_1", "splice_2", "wago_1"])
        self.assertEqual(built.overlaps, [])
        titles = [i.definition.title for i in built.instances if i.id.startswith(("splice", "wago"))]
        self.assertEqual(titles, ["WAGO 221-2411", "heat-shrink", "WAGO 221-413"])

    def test_a_wago_has_a_port_at_each_slot(self):
        ports = [p.fields for p in self.v["rig.ports"]]
        self.assertEqual([p["name"] for p in ports], ["power 1", "power 2", "power 3"])
        self.assertEqual([tuple(round(c.n * 1000, 2) for c in p["at"]) for p in ports],
                         [(34.5, -39.9, 4.05), (40.0, -39.9, 4.05), (45.5, -39.9, 4.05)])
        self.assertEqual({p["strip"].n * 1000 for p in ports}, {11.0})

    def test_the_bill_counts_wire_by_the_metre_and_the_hardware(self):
        names = [(i.name, i.count) for i in self.v["rig.bill"].items]
        self.assertEqual(names, [("22 AWG yellow PVC wire (m)", 1), ("22 AWG orange PVC wire (m)", 1), ("18 AWG red PVC wire (m)", 1),
                                 ("WAGO 221-2411 inline splice connector", 1), ("heat-shrink sleeve, 25 mm", 1),
                                 ("WAGO 221-413 lever connector", 1)])

    def test_a_wire_into_a_wago_is_cut_with_its_strip(self):
        feed = self.v["rig.feed"].fields
        self.assertAlmostEqual(feed["strip"].n * 1000, 11.0)
        line = [l for l in self.v["rig.cut"].split("\n") if l.startswith("power feed")][0]
        cut = int(line.split(": ")[1].split(" mm")[0])
        self.assertEqual(cut, math.ceil((feed["length"].n * 1000 + 11) * 1.05 / 5) * 5)

    def test_a_wago_has_two_three_or_five_poles(self):
        code, message = failure(wrap("export @cad module rig {\nimport std.wiring as wiring;\n"
                                     "const hub = wiring.wago(\"h\", at: [0 mm, 0 mm, 0 mm], facing: [0, 1, 0], along: [1, 0, 0], poles: 4);\n}"))
        self.assertEqual((code, message), ("WIRING_INVALID", "a WAGO 221 lever connector has 2, 3 or 5 poles, not 4"))



@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Checks(unittest.TestCase):
    ENDS = ("const a = wiring.port_at(\"a\", at: [0 mm, 0 mm, 50 mm], out: [1, 0, 0]);\n"
            "const b = wiring.port_at(\"b\", at: [300 mm, 0 mm, 50 mm], out: [-1, 0, 0]);\n")

    def run_check(self, body: str):
        return values(wrap("export @cad module rig {\nimport std.wiring as wiring;\n" + self.ENDS + body + "\n}"))

    def test_the_ampacity_table_and_the_bundle_factor(self):
        v = self.run_check("export const a22 = wiring.ampacity(22);\nexport const a18 = wiring.ampacity(18);\n"
                           "export const f3 = wiring.bundle_factor(3);\nexport const f5 = wiring.bundle_factor(5);\n"
                           "export const f12 = wiring.bundle_factor(12);")
        self.assertEqual((v["rig.a22"].n, v["rig.a18"].n), (7.0, 16.0))
        self.assertEqual((v["rig.f3"].n, v["rig.f5"].n, v["rig.f12"].n), (1.0, 0.8, 0.5))

    def test_a_wire_too_thin_for_its_current_fails(self):
        v = self.run_check("const w = wiring.route(\"thin\", wiring.hookup(24, \"red\"), from: a, to: b, current: 5 A);\n"
                           "export const t = wiring.check([w], supply: 5 V);")
        self.assertEqual(v["rig.t"].status, "fail")
        self.assertIn("✗ thin: 5 A in 24 AWG, which carries 3.5 A", v["rig.t"].message)
        self.assertIn("too thin, use a thicker gauge", v["rig.t"].message)

    def test_the_drop_is_copper_over_the_length(self):
        v = self.run_check("export const w = wiring.route(\"feed\", wiring.hookup(18, \"red\"), from: a, to: b, current: 10 A);\n"
                           "export const r = wiring.resistance(w);\nexport const v = wiring.drop(w);\n"
                           "export const t = wiring.check([w], supply: 5 V, max_drop: 0.01);")
        w = v["rig.w"].fields
        self.assertAlmostEqual(v["rig.r"].n, 1.724e-8 * w["length"].n / w["stock"].fields["copper"].n, places=12)
        self.assertAlmostEqual(v["rig.v"].n, 10 * v["rig.r"].n, places=12)
        self.assertEqual(v["rig.t"].status, "fail")  # 0.06 V of 5 V is more than 1 %
        self.assertIn("loses too much", v["rig.t"].message)

    def test_wires_in_a_bundle_are_derated(self):
        runs = ",\n".join(f"wiring.run(\"w{k}\", wiring.hookup(22, \"red\"), from: wiring.port_at(\"a{k}\", at: [-60 mm, {k * 10} mm, 0 mm], "
                          f"out: [0, -1, 0]), to: wiring.port_at(\"b{k}\", at: [60 mm, {k * 10} mm, 0 mm], out: [0, -1, 0]), "
                          f"follows: [c], current: 6 A)" for k in range(1, 6))
        v = self.run_check("const c = wiring.channel(\"c\", points: [[-50 mm, -20 mm, 0 mm], [50 mm, -20 mm, 0 mm]], face: [0, 0, 1]);\n"
                           f"export const ws = wiring.comb([{runs}]);\nexport const t = wiring.check(ws);")
        self.assertEqual({int(getattr(w.fields["bundled"], "n", w.fields["bundled"])) for w in v["rig.ws"]}, {5})
        self.assertEqual(v["rig.t"].status, "fail")  # 6 A against 7 A x 0.8 = 5.6 A
        self.assertIn("which carries 5.6 A in a bundle of 5", v["rig.t"].message)

    def test_no_currents_given_says_so(self):
        v = self.run_check("const w = wiring.route(\"w\", wiring.hookup(22, \"red\"), from: a, to: b);\nexport const t = wiring.check([w]);")
        self.assertEqual(v["rig.t"].message, "no wire says what current it carries or crosses a joint")


CABLES = """import std.cad as cad;
import std.assembly as asm;
import std.wiring as wiring;
import std.bom as bom;
import std.drawing as drw;
const plate = cad.box(size: [260 mm, 160 mm, 4 mm]);
const block = cad.box(size: [30 mm, 20 mm, 20 mm]);
const pcb = cad.box(size: [40 mm, 30 mm, 2 mm]);
export const robot = asm.assembly([asm.place(plate, id: "plate", at: [0 mm, 0 mm, -2 mm]),
    asm.place(block, id: "servo_1", at: [-60 mm, 60 mm, 10 mm]), asm.place(block, id: "servo_2", at: [0 mm, 60 mm, 10 mm]),
    asm.place(block, id: "servo_3", at: [60 mm, 60 mm, 10 mm]), asm.place(pcb, id: "board", at: [-100 mm, -50 mm, 6 mm])]);
const spine = wiring.channel("spine", points: [[-100 mm, 0 mm, 0 mm], [100 mm, 0 mm, 0 mm]], face: [0, 0, 1]);
export const cable = wiring.servo_cable();
fn lead(robot: Assembly, part: Text) -> wiring.Port = wiring.port(robot, part: part, name: part, at: [0 mm, -10 mm, -6 mm], out: [0, -1, 0]);
fn header(robot: Assembly, k: Int) -> wiring.Port =
    wiring.port(robot, part: "board", name: "channel " + text(k), at: [10 mm - k * 2.54 mm, 9 mm, 1 mm], out: [0, 0, 1], fitting: "housing");
export const runs = [
    wiring.run("servo 1", cable, from: header(robot, 2), to: lead(robot, "servo_1"), follows: [spine], lead: 150 mm, order: "zyx"),
    wiring.run("servo 2", cable, from: header(robot, 1), to: lead(robot, "servo_2"), follows: [spine], lead: 150 mm, order: "zyx"),
    wiring.run("servo 3", cable, from: header(robot, 0), to: lead(robot, "servo_3"), follows: [spine], lead: 150 mm, order: "zyx")];
export const wires = wiring.comb(runs);
export const ties = wiring.ties(runs);
export const harness = wiring.harness(wires, ties: ties);
export const clear = wiring.clear_of(robot, wires, ties: ties);
export const bill = bom.list(name: "harness", items: wiring.bill(wires, ties: ties));
export const cut = wiring.cut_list(wires);
export const drawn = wiring.drawn(wires);
export const map = drw.wiring_map(robot, drawn, name: "rig_wiring", title: "Test rig wiring");
"""


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Cables(unittest.TestCase):
    """Servo cables: three conductors in a flat ribbon, crimp housings on a header, plugs, ties, the wiring map."""

    @classmethod
    def setUpClass(cls):
        cls.v = values(wrap("export @cad module rig {\n" + CABLES + "\n}"))

    def test_a_servo_cable_is_three_conductors_side_by_side(self):
        c = self.v["rig.cable"].fields
        self.assertEqual(list(c["conductors"]), ["brown", "red", "orange"])
        self.assertTrue(c["flexible"])
        solid = 0.127 * 92 ** (10 / 39)  # 26 AWG
        self.assertAlmostEqual(c["diameter"].n * 1000, 1.15 * solid + 0.5, places=6)

    def test_each_conductor_is_a_solid_in_its_colour(self):
        insts = self.v["rig.harness"].instances
        ids = [i.id for i in insts]
        self.assertEqual(len([i for i in ids if i.startswith("wire_")]), 9)
        self.assertEqual(len([i for i in ids if i.startswith("fitting_")]), 3)
        self.assertEqual(len([i for i in ids if i.startswith("splice_")]), 3)
        self.assertGreaterEqual(len([i for i in ids if i.startswith("tie_")]), 1)
        names = [i.definition.title for i in insts if i.id.startswith("wire_")][:3]
        self.assertEqual(names, ["servo 1 brown", "servo 1 red", "servo 1 orange"])

    def test_the_harness_clears_the_robot_and_itself(self):
        self.assertTrue(self.v["rig.clear"])

    def test_a_cable_is_joined_by_its_plug_where_it_runs_alone(self):
        for w in self.v["rig.wires"]:
            self.assertEqual([sp.fields["kind"] for sp in w.fields["splices"]], ["plug"])
        self.assertIn("by its plug (crimp a socket housing on this end)", self.v["rig.cut"])
        self.assertIn("housing at channel 2", self.v["rig.cut"])

    def test_the_bill_counts_cable_housings_and_ties(self):
        items = {i.name: i.count for i in self.v["rig.bill"].items}
        self.assertEqual(items["26 AWG 3-conductor servo cable (brown, red, orange) (m)"], 1)
        self.assertEqual(items["3-pin servo socket housing (JR), for a lead's plug"], 3)
        self.assertEqual(items["3-pin crimp housing, 2.54 mm, with its contacts"], 3)
        self.assertEqual(items["cable tie, 2.5 mm wide"], len(self.v["rig.ties"]))

    def test_what_a_wiring_map_draws(self):
        d = self.v["rig.drawn"].fields
        self.assertEqual(len(d["paths"]), 9)
        self.assertEqual(list(d["labels"])[:3], ["", "servo 1", ""])
        self.assertEqual(list(d["colours"])[:3], ["#6B4226", "#C0261D", "#E0701A"])
        self.assertEqual([r[0] for r in d["rows"]], ["servo 1", "servo 2", "servo 3"])
        report = self.v["rig.map"].daponte_member("report")
        self.assertTrue(report.startswith("rig_wiring: 3 wires on the robot"), report)
        sheet = self.v["rig.map"].pages()[0]
        self.assertEqual(len([it for it in sheet.items if it[0] == "stroke" and it[3] == "#C0261D"]), 3)


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Fittings(unittest.TestCase):
    ENDS = ("const a = wiring.port_at(\"terminal\", at: [0 mm, 0 mm, 50 mm], out: [1, 0, 0], strip: 8 mm, fitting: \"ferrule\");\n"
            "const b = wiring.port_at(\"b\", at: [300 mm, 0 mm, 50 mm], out: [-1, 0, 0]);\n")

    def run_rig(self, body: str):
        return values(wrap("export @cad module rig {\nimport std.wiring as wiring;\nimport std.assembly as asm;\n"
                           "import std.cad as cad;\nimport std.bom as bom;\n" + self.ENDS + body + "\n}"))

    def test_a_bent_tube_takes_a_radius_for_each_corner(self):
        v = values(cad("export const t = cad.tube(path: [[0 mm, 0 mm, 0 mm], [100 mm, 0 mm, 0 mm], [100 mm, 60 mm, 0 mm], "
                       "[100 mm, 60 mm, 40 mm]], diameter: 3 mm, bends: [8 mm, 5 mm]);"))
        length = 100 + 60 + 40 - (2 * 8 - math.pi * 8 / 2) - (2 * 5 - math.pi * 5 / 2)
        self.assertAlmostEqual(v["parts.t"].shape.val().Volume(), math.pi * 1.5 ** 2 * length, places=6)
        code, msg = failure(cad("export const t = cad.tube(path: [[0 mm, 0 mm, 0 mm], [100 mm, 0 mm, 0 mm], [100 mm, 60 mm, 0 mm]], "
                                "diameter: 3 mm, bends: [8 mm, 5 mm]);"))
        self.assertEqual(code, "CAD_INVALID")
        self.assertIn("1 corners, but 2 bends were given", msg)

    def test_a_ferrule_is_drawn_and_bought_by_its_din_size(self):
        v = self.run_rig("export const w = wiring.route(\"feed\", wiring.hookup(18, \"red\"), from: a, to: b);\n"
                         "export const h = wiring.harness([w]);\n"
                         "export const bill = bom.list(name: \"h\", items: wiring.bill([w]));\n"
                         "export const cut = wiring.cut_list([w]);")
        fit = next(i for i in v["rig.h"].instances if i.id == "fitting_1")
        self.assertEqual(fit.definition.title, "bootlace ferrule 1 mm2")  # 18 AWG is 0.82 mm²: the 1 mm² ferrule, red
        self.assertEqual(fit.definition.material.colour, "#C0261D")
        self.assertIn("bootlace ferrule 1 mm², insulated (DIN 46228-4)", [i.name for i in v["rig.bill"].items])
        self.assertIn("ferrule at terminal", v["rig.cut"])

    def test_a_fitting_must_be_one_daponte_knows(self):
        code, msg = failure(wrap("export @cad module rig {\nimport std.wiring as wiring;\n"
                                 "export const p = wiring.port_at(\"x\", at: [0 mm, 0 mm, 0 mm], out: [1, 0, 0], fitting: \"lug\");\n}"))
        self.assertEqual(code, "WIRING_INVALID")
        self.assertIn("'lug'", msg)

    def test_a_cable_is_not_joined_by_a_wago_nor_a_wire_by_a_plug(self):
        code, msg = failure(wrap("export @cad module rig {\nimport std.wiring as wiring;\n" + self.ENDS +
                                 "export const w = wiring.route(\"s\", wiring.servo_cable(), from: a, to: b, lead: 100 mm, join: \"wago\");\n}"))
        self.assertEqual(code, "WIRING_INVALID")
        self.assertIn("a WAGO joins one wire", msg)
        code, msg = failure(wrap("export @cad module rig {\nimport std.wiring as wiring;\n" + self.ENDS +
                                 "export const w = wiring.route(\"s\", wiring.hookup(22, \"red\"), from: a, to: b, lead: 100 mm, join: \"plug\");\n}"))
        self.assertIn("a plug joins a cable's lead", msg)

    def test_a_wago_turned_any_way_lies_along_its_slots(self):
        v = self.run_rig("export const j = wiring.wago(\"p\", at: [0 mm, 0 mm, 0 mm], facing: [0.8660254, 0.5, 0], along: [-0.5, 0.8660254, 0]);")
        bb = v["rig.j"].fields["body"].shape.val().BoundingBox()
        self.assertAlmostEqual(bb.xlen, 20.2 * 0.8660254 + 13.1 * 0.5, places=3)
        self.assertAlmostEqual(bb.zlen, 8.1, places=4)

    def test_a_wire_across_a_joint_is_cut_for_its_longest_pose(self):
        v = self.run_rig("const b2 = wiring.port_at(\"b\", at: [300 mm, 0 mm, 90 mm], out: [-1, 0, 0]);\n"
                         "const rest = wiring.route(\"arm\", wiring.hookup(22, \"red\"), from: a, to: b);\n"
                         "const raised = wiring.route(\"arm\", wiring.hookup(22, \"red\"), from: a, to: b2);\n"
                         "export const w = wiring.across(rest, [raised], \"elbow\");\n"
                         "export const t = wiring.check([w]);\n"
                         "const soft = wiring.across(wiring.route(\"arm\", wiring.silicone(22, \"red\"), from: a, to: b), "
                         "[wiring.route(\"arm\", wiring.silicone(22, \"red\"), from: a, to: b2)], \"elbow\");\n"
                         "export const ok = wiring.check([soft]);\n"
                         "export const cut = wiring.cut_list([w]);")
        w = v["rig.w"].fields
        self.assertGreater(w["flex"].n * 1000, 30.0)
        self.assertEqual(w["joint"], "elbow")
        self.assertEqual(v["rig.t"].status, "fail")
        self.assertIn("work-hardens where it flexes, use silicone wire", v["rig.t"].message)
        self.assertEqual(v["rig.ok"].status, "pass")
        self.assertIn("it crosses the elbow: leave", v["rig.cut"])


if __name__ == "__main__":
    unittest.main()
