"""@fabricate(process: print3d) with std.print3d (roadmap item 59; spec 10.7): printability checks on the
design, and slicing through a pinned PrusaSlicer. Skipped without CadQuery; slicing also needs PrusaSlicer."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap

from daponte import buildcache, std_cad, std_print3d
from daponte.cli import main

PARTS = """export @cad module parts {
    import std.cad as cad;
    export const block = cad.extrude(cad.rect(40 mm, 20 mm), 10 mm);
    // a T: a 60 mm bar held up on a 10 mm post, so its underside overhangs
    const post = cad.extrude(cad.rect(10 mm, 20 mm), 20 mm);
    const bar = cad.translate(cad.extrude(cad.rect(60 mm, 20 mm), 5 mm), z: 20 mm);
    export const tee = cad.union(post, bar);
    export const long = cad.extrude(cad.rect(400 mm, 20 mm), 5 mm);
}
"""


def model(job: str, settings: str = "material: \"PETG\", layer: 0.2 mm, walls: 3, infill: 0.25") -> str:
    return wrap(PARTS + f"""export @fabricate(process: print3d) module prints {{
    import std.print3d as p3;
    const mk4 = p3.printer(name: "bench printer", bed: [250 mm, 210 mm, 220 mm], nozzle: 0.4 mm);
    const s = p3.settings({settings});
    export const job = {job};
}}""")


def codes(src: str) -> list[str]:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Printability(unittest.TestCase):
    def test_block_prints_without_overhang(self):
        job = values(model("p3.job(part: parts.block, printer: mk4, settings: s)"))["prints.job"]
        self.assertLess(job.overhang_mm2, 0.5)
        self.assertIn("no overhang steeper than 45°", job.report)

    def test_tee_has_measured_overhang(self):
        job = values(model("p3.job(part: parts.tee, printer: mk4, settings: s)"))["prints.job"]
        # the bar's underside outside the post: (60 - 10) x 20 mm
        self.assertAlmostEqual(job.overhang_mm2, 50 * 20, delta=1)
        self.assertIn("supports are off", job.report)

    def test_too_large_for_the_bed(self):
        self.assertEqual(codes(model("p3.job(part: parts.long, printer: mk4, settings: s)")), ["PRINT_TOO_LARGE"])

    def test_settings_are_checked(self):
        self.assertEqual(codes(model("p3.job(part: parts.block, printer: mk4, settings: s)",
                                     "material: \"wood\"")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(model("p3.job(part: parts.block, printer: mk4, settings: s)",
                                     "material: \"PLA\", layer: 0.4 mm")), ["PRINT_SETUP_INVALID"])
        self.assertEqual(codes(model("p3.job(part: parts.block, printer: mk4, settings: s)",
                                     "material: \"PLA\", infill: 20")), ["PRINT_SETUP_INVALID"])

    def test_print3d_needs_its_process(self):
        src = wrap(PARTS + """@fabricate(process: cnc) module wrong {
    import std.print3d as p3;
}""")
        self.assertEqual(check_text(src).diags.codes(), ["DOMAIN_CAPABILITY_REQUIRED"])

    def test_config_records_the_settings(self):
        job = values(model("p3.job(part: parts.block, printer: mk4, settings: s)"))["prints.job"]
        ini = std_print3d.config_ini(job)
        for line in ("bed_shape = 0x0,250x0,250x210,0x210", "layer_height = 0.2", "perimeters = 3",
                     "fill_density = 25%", "filament_type = PETG", "temperature = 240"):
            self.assertIn(line, ini)


@unittest.skipUnless(std_cad.available() and std_print3d.slicer_path(), "needs CadQuery and PrusaSlicer")
class Slicing(unittest.TestCase):
    def test_build_slices_with_the_pinned_slicer(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "print.dp"
            f.write_text(model("p3.job(part: parts.block, printer: mk4, settings: s)"), encoding="utf-8")
            out = Path(tmp) / "out"
            text = io.StringIO()
            with contextlib.redirect_stdout(text):
                self.assertEqual(main(["build", str(f), "--out", str(out)]), 0)
            gcode = (out / "prints_job.gcode").read_text(encoding="utf-8", errors="replace")
            self.assertIn("; estimated printing time", gcode)
            self.assertTrue((out / "prints_job.slicer.ini").exists())
            self.assertIn("print job, about", text.getvalue())
        self.assertIn("PrusaSlicer", buildcache.backend_id("manufacturing"))


if __name__ == "__main__":
    unittest.main()
