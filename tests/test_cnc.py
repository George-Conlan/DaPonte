"""@fabricate(process: cnc) / std.cnc: readable machining plans → G-code (milestone M4; spec 10, B07-B10)."""

import contextlib
import io
import re
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, codes, evaluate, values, wrap

from daponte import std_cad
from daponte.std_cnc import verify_gcode

ROOT = Path(__file__).resolve().parents[1]

PART = """
@cad module parts {
    import std.cad as cad;
    const bar = cad.box(size: [100 mm, 30 mm, 6 mm]);
    export const plate = cad.hole(bar, x: 30 mm, y: 0 mm, diameter: 10 mm + 0.015 mm - 0 mm tol, name: "bore");
}
"""


def cnc(steps: str, stock: str = "[110 mm, 40 mm, 6 mm]", extra: str = "") -> str:
    return wrap(PART + """
@fabricate(process: cnc) module mill {
    import std.cnc as cnc;
    const router = cnc.machine(name: "test router", travel: [300 mm, 300 mm, 60 mm],
                               max_spindle: 24000 rpm, max_feed: 3000 [mm/min]);
    const stock = cnc.stock(size: """ + stock + """, material: "aluminium");
    const em6 = cnc.end_mill(number: 1, diameter: 6 mm, flutes: 2);
    const em3 = cnc.end_mill(number: 2, diameter: 3 mm, flutes: 2);
    const dr10 = cnc.drill_bit(number: 3, diameter: 10 mm);
    """ + extra + """
    export const job = cnc.job(part: parts.plate, stock: stock, machine: router, steps: [""" + steps + """]);
}
""")


BORE = ("cnc.helical_bore(hole: parts.plate.features.bore, tool: em6, spindle: 18000 rpm, "
        "feed: 600 [mm/min], pitch: 0.5 mm)")
PROFILE = "cnc.profile(tool: em3, spindle: 20000 rpm, feed: 500 [mm/min], depth_per_pass: 1 mm)"
DRILL = ("cnc.drill(hole: parts.plate.features.bore, tool: dr10, spindle: 3000 rpm, feed: 100 [mm/min], "
         "peck: 2 mm)")


def run_errors(src):
    r = check_text(src)
    evaluate(r)
    return r.diags.codes()


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Cnc(unittest.TestCase):
    def job(self, steps, **kw):
        return values(cnc(steps, **kw))["mill.job"]

    def test_program_is_valid_and_readable(self):
        job = self.job(BORE + ", " + PROFILE)
        self.assertEqual(verify_gcode(job.gcode, (300, 300, 60)), [])
        for marker in ("G21  (units: millimetres)", "(STEP 1: helical bore hole 'bore'", "(STEP 2: cut the outside",
                       "M30"):
            self.assertIn(marker, job.gcode)
        # Every motion line carries either a comment or sits under a commented step header.
        self.assertLess(job.gcode.count("\n"), 200)

    def test_B07_bore_comes_from_the_named_feature(self):
        job = self.job(BORE)
        # Hole at x = 30, radius 5; 6 mm tool → path radius 2, so the helix starts at X32.
        self.assertIn("G0 X32 Y0", job.gcode)
        self.assertIn("I-2 J0", job.gcode)

    def test_through_cuts_reach_below_the_stock(self):
        job = self.job(BORE + ", " + PROFILE)
        self.assertIn("Z-6.5", job.gcode)  # 6 mm stock + 0.5 mm breakthrough

    def test_profile_uses_arcs_and_offsets_by_tool_radius(self):
        part = wrap(PART.replace("cad.box(size: [100 mm, 30 mm, 6 mm])",
                                 "cad.fillet_edges(cad.box(size: [100 mm, 30 mm, 6 mm]), radius: 5 mm)"))
        src = cnc(PROFILE).replace(PART, part[part.index("@cad"):part.rindex("}")])
        job = values(src)["mill.job"]
        self.assertIn("(arc, radius 6.5 mm)", job.gcode)  # 5 mm fillet + 1.5 mm tool radius
        self.assertEqual(verify_gcode(job.gcode, (300, 300, 60)), [])

    def test_side_hole_is_not_drilled_from_the_top(self):
        src = cnc(DRILL).replace(
            'name: "bore");', 'name: "bore");\n    export const side = cad.hole(plate, x: 0 mm, y: 0 mm, '
            'diameter: 3 mm, depth: 10 mm, face: "+x", name: "pin");').replace(
            "parts.plate.features.bore", "parts.side.features.pin").replace("part: parts.plate", "part: parts.side")
        r = check_text(src)
        self.assertTrue(r.ok, [d.render() for d in r.diags.items])
        evaluate(r)
        self.assertIn("MACHINING_SETUP_INVALID", r.diags.codes())
        self.assertIn("side of the part", " ".join(d.message for d in r.diags.items))

    def test_drill_pecks(self):
        job = self.job(DRILL)
        self.assertEqual(len(re.findall(r"peck \d+ to", job.gcode)), 4)  # 6.5 mm deep in 2 mm pecks

    def test_setup_sheet(self):
        job = self.job(BORE + ", " + PROFILE)
        self.assertIn("X0 Y0 at the **centre of the part**", job.sheet)
        self.assertIn("⌀10 mm +0.015/-0", job.sheet)
        self.assertIn("tolerance band", job.sheet)  # warns that helical boring won't hold 0.015 mm
        self.assertIn("| T1 | end mill (2 flutes) | 6 mm |", job.sheet)

    # ---- hand-writability: short plans with tool speeds, holes(), stock_for(), face()

    SHORT = """
@fabricate(process: cnc) module mill {
    import std.cnc as cnc;
    const router = cnc.machine(name: "test router", travel: [300 mm, 300 mm, 60 mm],
                               max_spindle: 24000 rpm, max_feed: 3000 [mm/min]);
    const em6 = cnc.end_mill(number: 1, diameter: 6 mm, flutes: 2, spindle: 18000 rpm, feed: 600 [mm/min]);
    const em3 = cnc.end_mill(number: 2, diameter: 3 mm, flutes: 2, spindle: 20000 rpm, feed: 500 [mm/min]);
    export const job = cnc.job(part: parts.plate,
        stock: cnc.stock_for(parts.plate, margin: 5 mm, extra_top: 1 mm, material: "aluminium"),
        machine: router, steps: [STEPS]);
}
"""

    def short(self, steps):
        return values(wrap(PART + self.SHORT.replace("STEPS", steps)))["mill.job"]

    def test_holes_machines_every_hole_with_tool_speeds(self):
        job = self.short("cnc.holes(tool: em6)")
        self.assertEqual([s.op for s in job.steps], ["helical_bore"])
        self.assertEqual(job.steps[0].rpm, 18000)
        self.assertIn("pitch 0.6 mm (default: 10% of tool ⌀)", job.sheet)
        self.assertEqual(verify_gcode(job.gcode, (300, 300, 60)), [])

    def test_a_pattern_of_holes_by_its_name(self):
        part = """
@cad module plates {
    import std.cad as cad;
    const block = cad.extrude(cad.rect(80 mm, 40 mm), 6 mm);
    const bolted = cad.holes(block, at: [[-30 mm, 0 mm], [-10 mm, 0 mm], [10 mm, 0 mm]], diameter: 6 mm, name: "bolts");
    export const plate = cad.hole(bolted, x: 30 mm, y: 0 mm, diameter: 6 mm, name: "bolts_extra");
}
"""
        mill = self.SHORT.replace("parts.plate", "plates.plate").replace(
            "    export const job", "    const d6 = cnc.drill_bit(number: 3, diameter: 6 mm, spindle: 3000 rpm, feed: 120 [mm/min]);\n    export const job", 1)

        def holes(steps):
            return [s.feature.name for s in values(wrap(part + mill.replace("STEPS", steps)))["mill.job"].steps]

        self.assertEqual(holes('cnc.holes(tool: d6, named: "bolts")'), ["bolts_1", "bolts_2", "bolts_3"])
        self.assertEqual(holes('cnc.holes(tool: d6, named: "bolts_extra")'), ["bolts_extra"])
        self.assertEqual(len(holes("cnc.holes(tool: d6)")), 4)
        r = check_text(wrap(part + mill.replace("STEPS", 'cnc.holes(tool: d6, named: "screws")')))
        evaluate(r)
        self.assertIn("FEATURE_REFERENCE_INVALID", r.diags.codes())

    def test_stock_for_sizes_the_stock(self):
        job = self.short("cnc.holes(tool: em6)")
        self.assertEqual(job.stock.size, (110.0, 40.0, 7.0))

    def test_face_removes_extra_top(self):
        job = self.short("cnc.face(tool: em6), cnc.holes(tool: em6), cnc.profile(tool: em3)")
        self.assertIn("face the stock down 1 mm", job.gcode)
        self.assertNotIn("thicker than the part", job.sheet)
        self.assertEqual(verify_gcode(job.gcode, (300, 300, 60)), [])

    def test_missing_face_is_noted(self):
        job = self.short("cnc.holes(tool: em6)")
        self.assertIn("thicker than the part", job.sheet)

    def test_same_tool_is_not_changed_twice(self):
        job = self.short("cnc.face(tool: em6), cnc.holes(tool: em6), cnc.profile(tool: em3)")
        self.assertEqual(job.gcode.count(" M6"), 2)
        self.assertIn("(same tool,", job.gcode)

    def test_missing_speeds_tell_you_what_to_write(self):
        r = check_text(cnc("cnc.profile(tool: em3)"))  # the long-form tools have no speeds
        evaluate(r)
        self.assertIn("MACHINING_SETUP_INCOMPLETE", r.diags.codes())
        self.assertIn("spindle: 18000 rpm", r.diags.items[-1].help)

    def test_end_mill_too_big_for_bore(self):
        src = cnc(BORE.replace("tool: em6", "tool: em12"),
                  extra="const em12 = cnc.end_mill(number: 4, diameter: 12 mm, flutes: 2);")
        self.assertIn("MACHINING_TOOL_INVALID", run_errors(src))

    def test_drill_needs_matching_bit(self):
        self.assertIn("MACHINING_TOOL_INVALID", run_errors(cnc(DRILL.replace("tool: dr10", "tool: em6"))))
        src = cnc(DRILL.replace("tool: dr10", "tool: dr8"), extra="const dr8 = cnc.drill_bit(number: 5, diameter: 8 mm);")
        self.assertIn("MACHINING_TOOL_INVALID", run_errors(src))

    def test_B10_part_must_fit_stock_and_machine(self):
        self.assertIn("MACHINING_SETUP_INVALID", run_errors(cnc(BORE, stock="[90 mm, 40 mm, 6 mm]")))
        self.assertIn("MACHINING_SETUP_INVALID", run_errors(cnc(BORE.replace("18000 rpm", "30000 rpm"))))

    def test_feature_must_belong_to_the_part(self):
        src = cnc(BORE.replace("parts.plate.features.bore", "parts.plate.features.nope"))
        self.assertEqual(codes(src), ["FEATURE_REFERENCE_INVALID"])

    def test_tool_number_reused(self):
        src = cnc(BORE + ", " + PROFILE.replace("tool: em3", "tool: clash"),
                  extra="const clash = cnc.end_mill(number: 1, diameter: 3 mm, flutes: 2);")
        self.assertIn("MACHINING_TOOL_INVALID", run_errors(src))

    def test_std_cnc_needs_cnc_module(self):
        self.assertEqual(codes(wrap("import std.cnc as cnc;")), ["DOMAIN_CAPABILITY_REQUIRED"])
        # each process has its own library: std.cnc is refused inside a laser module
        self.assertEqual(codes(wrap("@fabricate(process: laser) module l { import std.cnc as cnc; }")),
                         ["DOMAIN_CAPABILITY_REQUIRED"])

    def test_B08_checker_catches_a_corrupted_arc(self):
        job = self.job(BORE + ", " + PROFILE)
        # Move the end point of the first profile arc (the box corners become 1.5 mm arcs).
        line = next(ln for ln in job.gcode.splitlines() if "(arc, radius" in ln)
        x_word = line.split()[1]
        bad_line = line.replace(x_word, f"X{float(x_word[1:]) + 2:g}", 1)
        bad = job.gcode.replace(line, bad_line, 1)
        self.assertEqual(verify_gcode(job.gcode, (300, 300, 60)), [])
        self.assertTrue(any("arc radius" in p for p in verify_gcode(bad, (300, 300, 60))))
        nested = job.gcode.replace("(safe height)", "(safe height (5 mm))", 1)
        self.assertTrue(any("nested" in p for p in verify_gcode(nested, (300, 300, 60))))

    # ---- tabs, finishing allowance, tool length, second setup (roadmap item 9)

    def test_tabs_lift_only_on_the_deep_passes(self):
        job = self.job(PROFILE.replace("depth_per_pass: 1 mm", "depth_per_pass: 1 mm, tabs: 4"))
        # 6 mm stock, 1 mm tabs: the tool lifts to Z-5 on the passes at 6 and 6.5 mm, 4 tabs each.
        self.assertEqual(job.gcode.count("lift over it"), 8)
        self.assertIn("G1 Z-5 F500  (tab 1: lift over it)", job.gcode)
        self.assertIn("tab width 5 mm (default)", job.sheet)
        self.assertIn("leaves 4 tabs", job.sheet)
        self.assertNotIn("no tabs", job.sheet)
        self.assertEqual(verify_gcode(job.gcode, (300, 300, 60)), [])

    def test_tabs_sit_on_straight_edges(self):
        job = self.job(PROFILE.replace("depth_per_pass: 1 mm", "depth_per_pass: 1 mm, tabs: 2"))
        lines = job.gcode.splitlines()
        for i, ln in enumerate(lines):
            if "lift over it" in ln:
                # the move across the tab is a straight G1 at the tab's height
                self.assertTrue(lines[i + 1].startswith("G1 X"), lines[i + 1])

    def test_too_many_tabs_says_what_to_write(self):
        r = check_text(cnc(PROFILE.replace("depth_per_pass: 1 mm", "depth_per_pass: 1 mm, tabs: 40")))
        evaluate(r)
        self.assertIn("MACHINING_SETUP_INVALID", r.diags.codes())
        self.assertIn("tabs: 2", r.diags.items[-1].help)

    def test_finishing_allowance(self):
        job = self.job(PROFILE.replace("depth_per_pass: 1 mm", "depth_per_pass: 1 mm, finish: 0.3 mm, tabs: 2"))
        self.assertIn("finishing lap", job.gcode)
        # long edges: part 15 mm from the centre + 1.5 mm tool radius (+ 0.3 mm when roughing)
        self.assertRegex(job.gcode, r"Y-?16\.8\b")
        self.assertRegex(job.gcode, r"Y-?16\.5\b")
        self.assertEqual(verify_gcode(job.gcode, (300, 300, 60)), [])

    def test_hand_re_zero_is_the_default_tool_length_policy(self):
        job = self.job(BORE + ", " + PROFILE)
        self.assertEqual(job.gcode.count("M0  (PAUSE: re-zero Z"), 1)  # T1 was zeroed at setup; T2 needs it
        self.assertNotIn("G43", job.gcode)
        self.assertIn("set Z0 with T1", job.sheet)

    def test_tool_table_policy(self):
        src = cnc(BORE + ", " + PROFILE).replace("max_feed: 3000 [mm/min])",
                                                 "max_feed: 3000 [mm/min], tool_length_offsets: true)")
        job = values(src)["mill.job"]
        self.assertIn("G43 H1", job.gcode)
        self.assertIn("G43 H2", job.gcode)
        self.assertNotIn("M0", job.gcode)
        self.assertIn("tool table", job.sheet)
        bad = cnc(BORE).replace("max_feed: 3000 [mm/min])", "max_feed: 3000 [mm/min], tool_length_offsets: 1)")
        self.assertEqual(codes(bad), ["TYPE_MISMATCH"])

    def flipped(self, steps):
        return values(wrap(PART + self.SHORT.replace("extra_top: 1 mm", "extra_top: 1 mm, extra_bottom: 1 mm")
                           .replace("STEPS", steps)))["mill.job"]

    def test_flip_mirrors_and_tracks_thickness(self):
        job = self.flipped("cnc.face(tool: em6), cnc.holes(tool: em6), cnc.flip(), cnc.face(tool: em6), "
                           "cnc.holes(tool: em6), cnc.profile(tool: em3, tabs: 2)")
        self.assertEqual(job.stock.size[2], 8.0)
        self.assertIn("turn the part over about the Y axis", job.gcode)
        self.assertIn("G0 X32 Y0", job.gcode)   # setup 1: hole at x = 30, helix starts at 30 + 2
        self.assertIn("G0 X-28 Y0", job.gcode)  # setup 2: mirrored to x = -30
        self.assertIn("Z-8.5", job.gcode)  # setup 1 through-cut: 8 mm of stock
        self.assertIn("face the stock down 1 mm to the other side", job.gcode)
        self.assertIn("Z-7.5", job.gcode)  # setup 2: 7 mm left after the first facing
        self.assertNotIn("Z-8.5", job.gcode.split("turn the part over")[1])
        self.assertIn("spindle back on", job.gcode)
        self.assertNotIn("thicker than the part", job.sheet)
        self.assertIn("2 setups", job.sheet)
        self.assertEqual(verify_gcode(job.gcode, (300, 300, 60)), [])

    def test_bottom_extra_without_flip_is_noted(self):
        job = self.flipped("cnc.face(tool: em6), cnc.holes(tool: em6)")
        self.assertIn("add cnc.flip() and then a cnc.face step", job.sheet)

    def test_flip_errors(self):
        src = wrap(PART + self.SHORT.replace("STEPS", "cnc.flip(), cnc.holes(tool: em6)"))
        self.assertIn("MACHINING_SETUP_INVALID", run_errors(src))
        src = wrap(PART + self.SHORT.replace("STEPS", 'cnc.holes(tool: em6), cnc.flip(about: "z")'))
        self.assertIn("MACHINING_SETUP_INVALID", run_errors(src))

    def test_forearm_example_builds_gcode_and_sheet(self):
        from daponte.cli import main
        with tempfile.TemporaryDirectory() as out, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["build", str(ROOT / "examples/forearm/src/machining.dp"), "--out", out,
                                   "--format", "stl"]), 0)
            nc = (Path(out) / "milling_forearm_job.nc").read_text(encoding="utf-8")
            self.assertTrue((Path(out) / "milling_forearm_job.setup.md").is_file())
        self.assertEqual(verify_gcode(nc, (400, 400, 75)), [])

    def test_revision_moves_the_toolpath(self):
        from daponte.driver import check_file
        from daponte.impact import impact
        r = check_file(ROOT / "examples/forearm/src/machining.dp")
        # The example sizes its stock with cnc.stock_for, so a longer forearm gets longer stock
        # and the program regenerates with the bores and outline moved. (A fixed stock that is too
        # small is refused instead; see test_B10.)
        rep = impact(r, "forearm.length", "220 mm ± 0.15 mm")
        self.assertEqual(rep.now_fail, {})
        self.assertIn("milling.forearm_job", rep.changed)
        self.assertIn("milling.run_time", rep.changed)
        job = {s.qualified: v for s, v in rep.after_result.values}["milling.forearm_job"]
        self.assertEqual(job.stock.size[0], 260.0)  # 250 mm part + 2 × 5 mm margin
        self.assertIn("G0 X113 Y0", job.gcode)  # elbow bore moved to x = 110, helix starts at 110 + 3


if __name__ == "__main__":
    unittest.main()
