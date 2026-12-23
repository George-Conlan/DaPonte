"""cad.import_step and cad.bore (roadmap item 142): geometry made in another CAD tool, with named bores found by
pointing near them, behaves like a part drawn in Da Ponte. Skipped without CadQuery."""

import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values

from daponte import std_cad

SRC = """module t {
    export @cad module parts {
        import std.cad as cad;
        import std.material as mat;
        const raw = cad.import_step("FILE");
        const one = cad.bore(raw, near: [0 mm, 0 mm, 0 mm], name: "shoulder");
        export const link = mat.assign(cad.bore(one, near: NEAR, name: "elbow"), mat.named("petg"));
    }
    @mechanics module m {
        import std.mechanics as mech;
        export const l = mech.link_from(parts.link, joint: parts.link.features.shoulder,
                                        next: parts.link.features.elbow);
    }
}
"""


def _plate(path: Path, sideways: bool = False) -> None:
    """A 236 x 36 x 10 mm link with 22 mm bores 200 mm apart (and, if asked, a 6 mm cross hole along Y)."""
    import cadquery as cq

    w = (cq.Workplane("XY").box(236, 36, 10).translate((100, 0, 0)).faces(">Z").workplane(origin=(0, 0, 0))
         .pushPoints([(0, 0), (200, 0)]).hole(22))
    if sideways:
        w = w.cut(cq.Workplane("XZ").center(100, 0).circle(3).extrude(30, both=True))
    cq.exporters.export(w, str(path))


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class ImportStep(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        _plate(self.dir / "link.step")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def run_src(self, file="link.step", near="[200 mm, 3 mm, 0 mm]"):
        path = self.dir / "t.dp"
        path.write_text(SRC.replace("FILE", file).replace("NEAR", near), encoding="utf-8")
        r = check_text(path.read_text(encoding="utf-8"), str(path), path)
        ev = evaluate(r) if r.ok else None
        return r, ev

    def test_same_link_as_drawn_in_daponte(self):
        r, ev = self.run_src()
        v = {s.qualified: x for s, x in ev.values}
        vol = 236 * 36 * 10 - 2 * 3.141592653589793 * 11 ** 2 * 10  # mm^3
        self.assertAlmostEqual(v["m.l"].props.mass.n, vol * 1.27e-6, places=6)
        self.assertAlmostEqual(v["m.l"].to_next[0].n, 0.200, places=9)
        bore = v["parts.link"].features["elbow"]
        self.assertAlmostEqual(bore.diameter.n, 0.022, places=9)
        self.assertEqual(bore.axis, (0.0, 0.0, 1.0))

    def test_a_point_near_no_hole(self):
        r, ev = self.run_src(near="[100 mm, 0 mm, 0 mm]")
        self.assertIn("FEATURE_INVALID", r.diags.codes())
        self.assertIn("diameter 22 mm", r.diags.items[0].help)  # it lists the holes it did find

    def test_a_sideways_bore(self):
        _plate(self.dir / "cross.step", sideways=True)
        path = self.dir / "c.dp"
        path.write_text("""module c {
    export @cad module parts {
        import std.cad as cad;
        export const p = cad.bore(cad.import_step("cross.step"), near: [100 mm, 0 mm, 1 mm], name: "pin");
    }
}""", encoding="utf-8")
        r = check_text(path.read_text(encoding="utf-8"), str(path), path)
        v = {s.qualified: x for s, x in evaluate(r).values}
        pin = v["parts.p"].features["pin"]
        self.assertEqual(pin.axis, (0.0, 1.0, 0.0))
        self.assertAlmostEqual(pin.diameter.n, 0.006, places=9)

    def test_a_bore_in_a_part_with_angled_cuts(self):
        # Bores cut at an angle into a V block leave trimmed cylindrical faces; finding a bore reads every cylinder of
        # the part, and one such face anywhere used to stop cad.bore ("Geom_RectangularTrimmedSurface ... Cylinder").
        v = values("""module c {
    export @cad module parts {
        import std.cad as cad;
        fn bank(lean: Angle) -> Part = cad.rotate(cad.translate(cad.box(size: [120 mm, 150 mm, 100 mm]),
            y: 135 mm, z: 50 mm), axis: "z", angle: lean);
        fn bore(lean: Angle) -> Part = cad.rotate(cad.translate(
            cad.rotate(cad.cylinder(radius: 50 mm, height: 150 mm), axis: "x", angle: -90 deg), y: 100 mm, z: 50 mm),
            axis: "z", angle: lean);
        const case = cad.translate(cad.box(size: [250 mm, 150 mm, 100 mm]), y: -15 mm, z: 50 mm);
        const shell = cad.union(cad.union(case, bank(45 deg)), bank(-45 deg));
        const line_bore = cad.translate(cad.cylinder(radius: 35 mm, height: 102 mm), z: 50 mm);
        const cut = cad.cut(cad.cut(cad.cut(shell, bore(45 deg)), bore(-45 deg)), line_bore);
        export const p = cad.bore(cut, near: [0 mm, -35 mm, 50 mm], name: "main");
    }
}""")
        main = v["parts.p"].features["main"]
        self.assertAlmostEqual(main.diameter.n, 0.070, places=9)
        self.assertEqual(main.axis, (0.0, 0.0, 1.0))

    def test_missing_and_wrong_files(self):
        self.assertIn("ASSET_NOT_FOUND", self.run_src(file="nope.step")[0].diags.codes())
        (self.dir / "notes.txt").write_text("hello", encoding="utf-8")
        self.assertIn("CAD_IMPORT_FAILED", self.run_src(file="notes.txt")[0].diags.codes())
        (self.dir / "broken.step").write_text("ISO-10303-21;\nnot really a step file\n", encoding="utf-8")
        self.assertIn("CAD_IMPORT_FAILED", self.run_src(file="broken.step")[0].diags.codes())

    def test_the_file_is_a_build_input(self):
        from daponte import buildcache

        r, _ = self.run_src()
        sym = next(s for s in r.checker.symbols if s.qualified == "parts.link")
        before = buildcache.inputs_of(r.checker, [sym])
        _plate(self.dir / "link.step", sideways=True)  # edit the part in the other tool
        r2, _ = self.run_src()
        sym2 = next(s for s in r2.checker.symbols if s.qualified == "parts.link")
        self.assertNotEqual(before, buildcache.inputs_of(r2.checker, [sym2]))


if __name__ == "__main__":
    unittest.main()
