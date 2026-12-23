"""@fabricate(process: laser) with std.laser (roadmap item 60; spec 10.7): flat parts only, kerf compensation,
shelf nesting on a sheet, and SVG/DXF output. Skipped without CadQuery."""

import contextlib
import io
import math
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap

from daponte import std_cad
from daponte.cli import main

PARTS = """export @cad module parts {
    import std.cad as cad;
    export const plate = cad.hole(cad.extrude(cad.rect(100 mm, 60 mm), 3 mm), x: 20 mm, y: 0 mm,
                                  diameter: 10 mm, name: "mount");
    export const square = cad.extrude(cad.rect(100 mm, 100 mm), 3 mm);
    export const pocketed = cad.pocket(cad.extrude(cad.rect(50 mm, 50 mm), 3 mm), cad.rect(20 mm, 20 mm),
                                       name: "dish", depth: 1 mm);
    export const rounded = cad.fillet(cad.extrude(cad.rect(50 mm, 50 mm), 3 mm), edges: "top", radius: 1 mm);
    export const thick = cad.extrude(cad.rect(50 mm, 50 mm), 6 mm);
}
"""


def model(parts: str, sheet: str = "[300 mm, 200 mm]", extra: str = "") -> str:
    return wrap(PARTS + f"""export @fabricate(process: laser) module cut {{
    import std.laser as laser;
    const k40 = laser.cutter(name: "test laser", bed: [400 mm, 300 mm], kerf: 0.2 mm);
    const ply = laser.sheet(size: {sheet}, thickness: 3 mm, material: "birch plywood");
    export const job = laser.job(parts: [{parts}], sheet: ply, cutter: k40{extra});
}}""")


def codes(src: str) -> list[str]:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


def path_length(path):
    return sum(math.dist(a, b) for a, b in zip(path, path[1:] + path[:1]))


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Laser(unittest.TestCase):
    def test_kerf_compensation(self):
        job = values(model("parts.plate"))["cut.job"]
        label, paths, area = job.placed[0]
        outer = max(paths, key=path_length)
        hole = min(paths, key=path_length)
        self.assertAlmostEqual(path_length(outer), 2 * (100.2 + 60.2), delta=0.01)  # outward by kerf/2
        self.assertAlmostEqual(path_length(hole), math.pi * (10 - 0.2), delta=0.05)  # hole inward by kerf/2
        self.assertIn("parts.plate", label)
        # where the hole is: 20 mm right of the plate's centre, which sits 3 mm (the spacing) + 50.1 mm in on the
        # sheet (Open CASCADE 7.9 offset a lone circle to twice its place, 20 mm too far)
        xs, ys = [p[0] for p in hole], [p[1] for p in hole]
        self.assertAlmostEqual((min(xs) + max(xs)) / 2, 3 + 50.1 + 20, delta=0.01)
        self.assertAlmostEqual((min(ys) + max(ys)) / 2, 3 + 30.1, delta=0.01)

    def test_paths_follow_the_outline(self):
        """Each path runs along the outline edge after edge, never jumping across the part, also where the kernel
        keeps an edge reversed (an outline with no kerf to offset it, a slot's arcs): the cut is the perimeter."""
        src = model("parts.plate").replace("kerf: 0.2 mm", "kerf: 0 mm")
        job = values(src)["cut.job"]
        _, paths, _ = job.placed[0]
        self.assertAlmostEqual(sum(path_length(p) for p in paths), 2 * (100 + 60) + 2 * 5 * math.sin(math.pi / 63) * 63,
                               delta=0.01)
        self.assertIn("0.351 m of cut", job.report)

    def test_spline_outlines_offset_whole(self):
        """An outline with a spline offset for the kerf all the way round: Open CASCADE's sharp-corner offset gave
        back one open edge along such an outline (the cut was its last line alone), so arc joins are used there."""
        src = model("parts.leaf").replace("export const thick", "export const leaf = cad.extrude(cad.outline(start: [0 mm, 0 mm], "
                                          "segments: [cad.line([40 mm, 0 mm]), cad.spline([50 mm, 15 mm], through: [[48 mm, 5 mm]]), "
                                          "cad.line([0 mm, 20 mm])]), 3 mm);\n    export const thick")
        job = values(src)["cut.job"]
        _, paths, _ = job.placed[0]
        self.assertEqual(len(paths), 1)
        self.assertAlmostEqual(path_length(paths[0]), 131.2, delta=0.5)
        self.assertIn("0.131 m of cut", job.report)

    def test_nesting_and_utilization(self):
        v = values(model("parts.plate, parts.plate, parts.plate, parts.plate") + "")
        job = v["cut.job"]
        self.assertEqual(len(job.placed), 4)
        xs = [p[0] for _, paths, _ in job.placed for path in paths for p in path]
        ys = [p[1] for _, paths, _ in job.placed for path in paths for p in path]
        self.assertTrue(min(xs) >= 0 and max(xs) <= 300 and min(ys) >= 0 and max(ys) <= 200)
        self.assertIn("shelf packing, not optimal", job.report)
        self.assertGreater(job.used_area / (300 * 200), 0.3)

    def test_sheet_full(self):
        r = check_text(model("parts.square, parts.square, parts.square, parts.square, parts.square, parts.square, "
                             "parts.square"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["LASER_SHEET_FULL"])
        self.assertIn("do not fit", r.diags.items[0].message)

    def test_only_flat_parts(self):
        r = check_text(model("parts.pocketed"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["LASER_NOT_PLANAR"])
        self.assertIn("at z = 2 mm", r.diags.items[0].message)
        self.assertEqual(codes(model("parts.rounded")), ["LASER_NOT_PLANAR"])
        self.assertEqual(codes(model("parts.thick")), ["LASER_THICKNESS_MISMATCH"])

    def test_inputs_are_checked(self):
        self.assertEqual(check_text(model("parts.plate", sheet="[300 mm, 200 mm, 3 mm]")).diags.codes(),
                         ["TYPE_MISMATCH"])
        src = wrap(PARTS + """@fabricate(process: cnc) module wrong {
    import std.laser as laser;
}""")
        self.assertEqual(check_text(src).diags.codes(), ["DOMAIN_CAPABILITY_REQUIRED"])

    def test_build_writes_svg_and_dxf(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "cut.dp"
            f.write_text(model("parts.plate, parts.plate"), encoding="utf-8")
            out = Path(tmp) / "out"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["build", str(f), "--out", str(out)]), 0)
            svg = (out / "cut_job.svg").read_text(encoding="utf-8")
            self.assertIn('width="300mm" height="200mm"', svg)
            self.assertEqual(svg.count("<path"), 4)  # two outlines and two holes
            dxf = (out / "cut_job.dxf").read_text(encoding="utf-8")
            self.assertEqual(dxf.count("POLYLINE"), 4)
            self.assertTrue(dxf.rstrip().endswith("EOF"))


if __name__ == "__main__":
    unittest.main()
