"""CNC completion (roadmap item 58; spec 10, B08, B09): pockets and slots cleared from CAD features with a
finishing pass, a LinuxCNC dialect, and an independent check that catches duplicate radius compensation
and missing modal state. Skipped without CadQuery."""

import math
import re
import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import std_cad
from daponte.std_cnc import verify_gcode

PART = """
@cad module parts {
    import std.cad as cad;
    const plate = cad.extrude(cad.rect(80 mm, 40 mm), 10 mm);
    const a = cad.pocket(plate, cad.rect(30 mm, 20 mm, x: -15 mm), name: "tray", depth: 4 mm);
    const b = cad.pocket(a, cad.circle(6 mm, x: 22 mm, y: 10 mm), name: "cup", depth: 3 mm);
    const c = cad.slot(b, x: 22 mm, y: -10 mm, length: 24 mm, width: 8 mm, name: "adjust", depth: 2 mm);
    export const part = cad.hole(c, x: -30 mm, y: 15 mm, diameter: 4 mm, name: "pin");
    export const poly = cad.pocket(plate, cad.polygon([[0 mm, 0 mm], [10 mm, 0 mm], [0 mm, 10 mm]]),
                                   name: "wedge", depth: 2 mm);
}
"""


def mill(steps: str, dialect: str = "", part: str = "parts.part") -> str:
    return wrap(PART + f"""
@fabricate(process: cnc) module mill {{
    import std.cnc as cnc;
    const router = cnc.machine(name: "test router", travel: [300 mm, 300 mm, 60 mm],
                               max_spindle: 24000 rpm, max_feed: 3000 [mm/min]{dialect});
    const stock = cnc.stock_for({part}, margin: 5 mm, material: "aluminium");
    const em6 = cnc.end_mill(number: 1, diameter: 6 mm, flutes: 2, spindle: 18000 rpm, feed: 600 [mm/min]);
    const em3 = cnc.end_mill(number: 2, diameter: 3 mm, flutes: 2, spindle: 20000 rpm, feed: 400 [mm/min]);
    export const job = cnc.job(part: {part}, stock: stock, machine: router, steps: [{steps}]);
}}
""")


ALL = ("cnc.pocket(parts.part.features.tray, em6, finish: 0.2 mm), cnc.pocket(parts.part.features.cup, em3), "
       "cnc.pocket(parts.part.features.adjust, em3)")


def codes(src: str) -> list[str]:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


def block(gcode: str, title: str) -> list[str]:
    lines = gcode.splitlines()
    start = next(i for i, ln in enumerate(lines) if title in ln)
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("(STEP ")), len(lines))
    return lines[start:end]


def xy_moves(lines):
    pts = []
    x = y = None
    for ln in lines:
        code = ln.split("(")[0]
        mx, my = re.search(r"X(-?[\d.]+)", code), re.search(r"Y(-?[\d.]+)", code)
        if mx:
            x = float(mx.group(1))
        if my:
            y = float(my.group(1))
        if code.startswith(("G1", "G2", "G3")) and x is not None and y is not None:
            pts.append((x, y))
    return pts


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Pockets(unittest.TestCase):
    def test_program_checks_clean(self):
        job = values(mill(ALL))["mill.job"]
        self.assertEqual(verify_gcode(job.gcode, job.machine.travel), [])

    def test_rect_pocket_stays_inside_its_walls(self):
        job = values(mill(ALL))["mill.job"]
        lines = block(job.gcode, "clear pocket 'tray'")
        # tool centre within the pocket minus the tool radius: x -30..0 -> -27..-3, y -10..10 -> -7..7
        for x, y in xy_moves(lines):
            self.assertTrue(-27.0 - 1e-6 <= x <= -3.0 + 1e-6 and -7.0 - 1e-6 <= y <= 7.0 + 1e-6, (x, y))
        text = "\n".join(lines)
        self.assertIn("Z-4", text)  # down to the pocket floor
        self.assertIn("finishing lap: the last 0.2 mm", text)
        self.assertIn("X-27 Y7", text)  # the finishing lap reaches the full wall position

    def test_circle_and_slot_use_arcs(self):
        job = values(mill(ALL))["mill.job"]
        cup = "\n".join(block(job.gcode, "clear pocket 'cup'"))
        self.assertIn("G3", cup)
        self.assertIn("radius 4.5 mm", cup)  # 6 mm pocket radius minus the 1.5 mm tool radius
        slot = block(job.gcode, "clear slot 'adjust'")
        self.assertTrue(any(ln.startswith("G2") for ln in slot))
        for x, y in xy_moves(slot):  # the slot is 24 x 8 mm around (22, -10): centres stay 1.5 mm inside
            self.assertLessEqual(abs(y + 10) - 1e-6, 2.5)
            self.assertLessEqual(abs(x - 22) - 1e-6, 12 - 1.5)

    def test_tool_too_big(self):
        r = check_text(mill("cnc.pocket(parts.part.features.adjust, cnc.end_mill(number: 3, diameter: 10 mm, spindle: 12000 rpm, feed: 500 [mm/min], "
                            "flutes: 2))"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["MACHINING_TOOL_INVALID"])

    def test_bore_is_not_a_pocket(self):
        self.assertEqual(check_text(mill("cnc.pocket(parts.part.features.pin, em3)")).diags.codes(), ["TYPE_MISMATCH"])

    def test_polygon_pockets_are_refused(self):
        r = check_text(mill("cnc.pocket(parts.poly.features.wedge, em3)", part="parts.poly"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["MACHINING_SETUP_INVALID"])
        self.assertIn("polygon outline", r.diags.items[0].message)

    def test_pocket_after_flip_is_refused(self):
        self.assertEqual(codes(mill("cnc.flip(), cnc.pocket(parts.part.features.tray, em6)")),
                         ["MACHINING_SETUP_INVALID"])


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Verifier(unittest.TestCase):
    def test_B09_duplicate_radius_compensation_is_detected(self):
        job = values(mill(ALL))["mill.job"]
        tampered = job.gcode.replace("G17  (XY plane for arcs)", "G17  (XY plane for arcs)\nG41 D1")
        problems = verify_gcode(tampered, job.machine.travel)
        self.assertTrue(any("duplicate radius compensation" in p for p in problems), problems)

    def test_B08_modal_state_is_checked(self):
        job = values(mill(ALL))["mill.job"]
        no_spindle = re.sub(r"S\d+ M3", "", job.gcode)
        self.assertTrue(any("spindle off" in p for p in verify_gcode(no_spindle, job.machine.travel)))
        no_feed = re.sub(r" F[\d.]+", "", job.gcode)
        self.assertTrue(any("before any feed rate" in p for p in verify_gcode(no_feed, job.machine.travel)))

    def test_linuxcnc_dialect(self):
        job = values(mill(ALL, dialect=", dialect: \"linuxcnc\""))["mill.job"]
        self.assertIn("G64 P0.01", job.gcode)
        self.assertIn("G40", job.gcode)
        self.assertEqual(verify_gcode(job.gcode, job.machine.travel), [])
        self.assertEqual(check_text(mill(ALL, dialect=", dialect: \"fanuc\"")).diags.codes(), ["TYPE_MISMATCH"])


if __name__ == "__main__":
    unittest.main()
