"""CNC programs that could ruin a part or hurt someone (roadmap item 200a): each job's G-code is replayed on a height
map (gcode_sim) and held against the design. Skipped without CadQuery."""

import unittest

import gcode_sim
from helpers import check_text, evaluate, values, wrap

from daponte import std_cad
from daponte.std_cnc import verify_gcode


def job_src(parts: str, steps: str, stock: str = "margin: 5 mm", part: str = "parts.part") -> str:
    return wrap("@cad module parts {\n    import std.cad as cad;\n" + parts + "\n}\n" + f"""
@fabricate(process: cnc) module mill {{
    import std.cnc as cnc;
    const router = cnc.machine(name: "test router", travel: [400 mm, 400 mm, 80 mm],
                               max_spindle: 24000 rpm, max_feed: 3000 [mm/min]);
    const stock = cnc.stock_for({part}, {stock}, material: "aluminium");
    const em6 = cnc.end_mill(number: 1, diameter: 6 mm, flutes: 2, spindle: 18000 rpm, feed: 600 [mm/min]);
    const em3 = cnc.end_mill(number: 2, diameter: 3 mm, flutes: 2, spindle: 20000 rpm, feed: 400 [mm/min]);
    const d5 = cnc.drill_bit(number: 3, diameter: 5 mm, spindle: 3000 rpm, feed: 200 [mm/min]);
    export const job = cnc.job(part: {part}, stock: stock, machine: router, steps: [{steps}]);
}}
""")


def job(parts: str, steps: str, **kw):
    out = values(job_src(parts, steps, **kw))["mill.job"]
    problems = verify_gcode(out.gcode, out.machine.travel)
    assert not problems, problems
    return out


def error(parts: str, steps: str, **kw) -> str:
    r = check_text(job_src(parts, steps, **kw))
    assert r.ok, [d.render() for d in r.diags]
    evaluate(r)
    assert r.diags.items, "it was accepted"
    d = r.diags.items[0]
    return f"{d.code}: {d.message} {d.help or ''}"


PLATE = "    const plate = cad.extrude(cad.rect(60 mm, 40 mm), 10 mm);\n"
FLAT = PLATE + "    export const part = plate;"


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Base(unittest.TestCase):
    def exact(self, j, up=1, setup=0, top=0.0, **kw):
        setups, crashes = gcode_sim.run(j)
        self.assertEqual(crashes, [])
        gouged, left = gcode_sim.wrong(setups[setup], j.part, up=up, top=top, **kw)
        self.assertEqual((gouged[:3], left[:3]), ([], []))
        return setups


class Tabs(Base):
    EXTRA = {"stock": "margin: 5 mm, extra_bottom: 2 mm"}

    def test_facing_the_tabs_away_is_refused(self):
        e = error(FLAT, "cnc.profile(tool: em6, tabs: 4), cnc.flip(), cnc.face(tool: em6)", **self.EXTRA)
        self.assertIn("MACHINING_SETUP_INVALID: facing this side cuts away the tabs that hold the part", e)
        self.assertIn("tab_height: 3 mm", e)

    def test_the_height_it_asks_for_is_accepted(self):
        j = job(FLAT, "cnc.profile(tool: em6, tabs: 4, tab_height: 3 mm), cnc.flip(), cnc.face(tool: em6)", **self.EXTRA)
        self.assertIn("faces the tabs from step 1 down to 1 mm thick", j.sheet)

    def test_the_outline_last_is_accepted(self):
        job(FLAT, "cnc.face(tool: em6), cnc.flip(), cnc.face(tool: em6), cnc.profile(tool: em6, tabs: 4)", **self.EXTRA)

    def test_a_second_outline_from_the_other_side_is_refused(self):
        self.assertIn("cuts away the tabs", error(FLAT, "cnc.profile(tool: em6, tabs: 4), cnc.flip(), "
                                                        "cnc.profile(tool: em6, tabs: 4)"))


class Origin(Base):
    OFF = ("    const block = cad.extrude(cad.rect(60 mm, 40 mm, x: 30 mm, y: 20 mm), 10 mm);\n"
           "    const a = cad.pocket(block, cad.rect(20 mm, 14 mm, x: 15 mm, y: 12 mm), name: \"tray\", depth: 4 mm);\n"
           "    export const part = cad.hole(a, x: 50 mm, y: 30 mm, diameter: 8 mm, name: \"pin\");")

    def test_the_program_is_measured_from_the_parts_centre(self):
        j = job(self.OFF, "cnc.pocket(parts.part.features.tray, em6), cnc.holes(em6), cnc.profile(tool: em6, tabs: 2)")
        self.exact(j, near=1.6)
        self.assertIn("own X0 Y0 is at X-30 Y-20 from there", j.sheet)
        self.assertIn("own X0 Y0 is at X-30 Y-20 from there", j.gcode)
        self.assertIn("G0 X21 Y10", j.gcode)  # the hole at (50, 30), 1 mm out along the helix

    def test_and_after_a_flip(self):
        j = job(self.OFF, "cnc.pocket(parts.part.features.tray, em6), cnc.flip(), cnc.holes(em6)")
        self.exact(j, up=-1, setup=1)


class Pockets(Base):
    def pocket(self, sketch: str, tool: str = "em6", extra: str = "", depth: str = ", depth: 4 mm") -> object:
        return job(PLATE + f"    export const part = cad.pocket(plate, {sketch}, name: \"p\"{depth});",
                   f"cnc.pocket(parts.part.features.p, {tool}{extra})")

    def test_rounded_rectangle(self):
        self.exact(self.pocket("cad.rounded_rect(36 mm, 20 mm, 5 mm)"))
        self.exact(self.pocket("cad.round_corners(cad.rect(36 mm, 20 mm), 5 mm)", extra=", finish: 0.2 mm"))

    def test_tighter_corners_than_the_tool_are_noted(self):
        j = self.pocket("cad.rounded_rect(36 mm, 20 mm, 2 mm)")
        self.assertIn("cannot reach 4 edges", j.sheet)

    def test_polygons(self):
        self.exact(self.pocket("cad.polygon([[-20 mm, -12 mm], [20 mm, -12 mm], [0 mm, 14 mm]])", "em3"), near=1.5)
        self.exact(self.pocket("cad.polygon([[-22 mm, -14 mm], [22 mm, -14 mm], [22 mm, 14 mm], [10 mm, 14 mm], "
                               "[10 mm, -2 mm], [-10 mm, -2 mm], [-10 mm, 14 mm], [-22 mm, 14 mm]])",
                               extra=", finish: 0.3 mm"), near=1.6)

    def test_right_through(self):
        j = self.pocket("cad.polygon([[-20 mm, -12 mm], [20 mm, -12 mm], [20 mm, 12 mm], [0 mm, 4 mm]])", "em3", depth="")
        self.exact(j, near=1.6)

    def test_a_wide_stepover_leaves_no_strip(self):
        self.exact(self.pocket("cad.rect(30 mm, 21 mm)", extra=", stepover: 5.5 mm"), near=1.6)

    def test_a_neck_the_tool_cannot_pass(self):
        e = error(PLATE + "    export const part = cad.pocket(plate, cad.polygon([[-20 mm, -10 mm], [-4 mm, -10 mm], "
                  "[-4 mm, -2 mm], [4 mm, -2 mm], [4 mm, -10 mm], [20 mm, -10 mm], [20 mm, 10 mm], [4 mm, 10 mm], "
                  "[4 mm, 2 mm], [-4 mm, 2 mm], [-4 mm, 10 mm], [-20 mm, 10 mm]]), name: \"p\", depth: 3 mm);",
                  "cnc.pocket(parts.part.features.p, em6)")
        self.assertIn("MACHINING_TOOL_INVALID: the tool is too wide for pocket 'p': it cannot get through", e)


class Holes(Base):
    def holes(self, args: str, steps: str, **kw):
        return job(PLATE + f"    export const part = cad.hole(plate, x: 5 mm, y: 3 mm, {args}, name: \"h\");", steps, **kw)

    CB = "diameter: 5 mm, counterbore: 11 mm, counterbore_depth: 4 mm"

    def test_a_blind_hole_stops_at_its_depth(self):
        setups = self.exact(self.holes("diameter: 5 mm, depth: 6 mm", "cnc.drill(parts.part.features.h, d5)"), near=3.0)
        self.assertAlmostEqual(setups[0].at(5, 3), -6 - 2.5 / 1.6643, places=2)  # with the drill's point below
        setups = self.exact(self.holes("diameter: 14 mm, depth: 5 mm", "cnc.holes(em6)", stock="margin: 5 mm, extra_top: 1 mm"),
                            near=3.0, inside=lambda x, y: (x - 5) ** 2 + (y - 3) ** 2 > 60 ** 2)
        self.assertAlmostEqual(setups[0].at(5, 3), -6, places=2)

    def test_a_blind_hole_is_not_cut_from_the_other_side(self):
        e = error(PLATE + "    export const part = cad.hole(plate, x: 5 mm, y: 3 mm, diameter: 5 mm, depth: 6 mm, name: \"h\");",
                  "cnc.face(em6), cnc.flip(), cnc.drill(parts.part.features.h, d5)")
        self.assertIn("machine it before cnc.flip()", e)

    def test_counterbore_is_cut_with_the_hole(self):
        self.exact(self.holes(self.CB, "cnc.helical_bore(parts.part.features.h, em3)"))

    def test_counterbore_after_a_drill(self):
        j = self.holes(self.CB, "cnc.drill(parts.part.features.h, d5), cnc.counterbore(parts.part.features.h, em6)")
        self.exact(j)
        self.assertNotIn("No step cuts", j.sheet)

    def test_a_counterbore_left_out_is_said(self):
        j = self.holes(self.CB, "cnc.holes(d5)")
        self.assertIn("No step cuts the ⌀11 mm counterbore of hole 'h'", j.sheet)

    def test_no_loose_core(self):
        self.exact(self.holes("diameter: 26 mm", "cnc.helical_bore(parts.part.features.h, em6)"))

    def test_holes_takes_the_ones_the_tool_makes(self):
        two = (PLATE + "    const a = cad.hole(plate, x: -15 mm, y: 0 mm, diameter: 5 mm, name: \"screw\");\n"
               "    export const part = cad.hole(a, x: 10 mm, y: 0 mm, diameter: 18 mm, name: \"bearing\");")
        j = job(two, "cnc.holes(d5), cnc.helical_bore(parts.part.features.bearing, em6)")
        self.assertEqual([s.op for s in j.steps], ["drill", "helical_bore"])
        self.exact(j)
        self.assertIn("No step cuts hole 'bearing' ⌀18 mm", job(two, "cnc.holes(d5)").sheet)

    def test_tapped_and_countersunk_holes_are_said(self):
        self.assertIn("is tapped M6", self.holes('thread: "M6"', "cnc.holes(d5)").sheet)
        self.assertIn("has a countersink", self.holes("diameter: 5 mm, countersink: 10 mm", "cnc.holes(d5)").sheet)


class Outline(Base):
    def test_a_smaller_bottom_does_not_shrink_the_part(self):
        j = job("    const low = cad.extrude(cad.rect(50 mm, 30 mm), 4 mm);\n"
                "    export const part = cad.union(low, cad.translate(cad.extrude(cad.rect(60 mm, 40 mm), 6 mm), z: 5 mm));",
                "cnc.profile(tool: em6)")
        self.exact(j)

    def test_a_gap_narrower_than_the_tool_is_said(self):
        j = job("    const plate = cad.extrude(cad.rect(60 mm, 40 mm), 10 mm);\n"
                "    export const part = cad.cut(plate, cad.translate(cad.extrude(cad.rect(4 mm, 20 mm), 30 mm), y: 20 mm));",
                "cnc.profile(tool: em6, tabs: 2)")
        self.assertIn("cannot reach", j.sheet)


if __name__ == "__main__":
    unittest.main()
