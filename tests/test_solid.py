"""std.solid (roadmap item 178j): solids written in Da Ponte on OpenCascade through Gmsh's C API agree with std.cad
(CadQuery's OpenCascade) on the same parts: volumes, a mass, an area, a centre and a bounding box, from a constant
and from a native program. The two OpenCascade versions may differ in the last digits of a rounded part, so the
volumes are compared to a part in a billion."""

import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts src on the path)

from daponte import clibs
from daponte.driver import check_file, evaluate

HAVE_GMSH = importlib.util.find_spec("gmsh") is not None
HAVE_CQ = importlib.util.find_spec("cadquery") is not None

PARTS = {
    "block": ("solid.box(size: [10 mm, 20 mm, 30 mm])", "cad.box(size: [10 mm, 20 mm, 30 mm])"),
    "rod": ("solid.cylinder(radius: 5 mm, height: 10 mm)", "cad.cylinder(radius: 5 mm, height: 10 mm)"),
    "ball": ("solid.sphere(radius: 3 mm)", "cad.sphere(radius: 3 mm)"),
    "plate": ('solid.fillet(solid.box(size: [60 mm, 40 mm, 6 mm]), edges: "vertical", radius: 5 mm)',
              'cad.fillet(cad.box(size: [60 mm, 40 mm, 6 mm]), edges: "vertical", radius: 5 mm)'),
    "drilled": ('solid.cut(solid.fillet(solid.box(size: [60 mm, 40 mm, 6 mm]), edges: "vertical", radius: 5 mm), '
                'solid.translate(solid.cylinder(radius: 4 mm, height: 10 mm), x: 20 mm))',
                'cad.cut(cad.fillet(cad.box(size: [60 mm, 40 mm, 6 mm]), edges: "vertical", radius: 5 mm), '
                'cad.translate(cad.cylinder(radius: 4 mm, height: 10 mm), x: 20 mm))'),
    "wedge": ("solid.extrude(solid.polygon([[0 mm, 0 mm], [10 mm, 0 mm], [0 mm, 10 mm]]), height: 4 mm)",
              "cad.extrude(cad.polygon(points: [[0 mm, 0 mm], [10 mm, 0 mm], [0 mm, 10 mm]]), height: 4 mm)"),
    "ring": ("solid.revolve(solid.rect(width: 2 mm, height: 10 mm, x: 6 mm))",
             "cad.revolve(cad.rect(width: 2 mm, height: 10 mm, x: 6 mm))"),
    "puck": ("solid.extrude(solid.circle(radius: 7 mm, x: 2 mm), height: 3 mm)",
             "cad.extrude(cad.circle(radius: 7 mm, x: 2 mm), height: 3 mm)"),
    "joined": ("solid.union(solid.box(size: [10 mm, 10 mm, 10 mm]), solid.translate(solid.box(size: [10 mm, 10 mm, 10 mm]), x: 5 mm))",
               "cad.union(cad.box(size: [10 mm, 10 mm, 10 mm]), cad.translate(cad.box(size: [10 mm, 10 mm, 10 mm]), x: 5 mm))"),
    "edged": ('solid.chamfer(solid.box(size: [20 mm, 20 mm, 10 mm]), edges: "top", size: 1 mm)',
              'cad.chamfer(cad.box(size: [20 mm, 20 mm, 10 mm]), edges: "top", size: 1 mm)'),
}

SOURCE = """module compared {
    import std.io as io;
    import std.solid as solid;

%(solids)s

    export const block_area = solid.area(solid.box(size: [10 mm, 20 mm, 30 mm]));
    export const moved_centre = solid.center(solid.translate(solid.box(size: [10 mm, 20 mm, 30 mm]), x: 5 mm, z: -2 mm));
    export const ball_bounds = solid.bounds(solid.sphere(radius: 3 mm));
    export const cube_mass = solid.mass(solid.box(size: [10 mm, 10 mm, 10 mm]), density: 2.7 [g/cm^3]);
    export const meshed = solid.mesh(solid.box(size: [10 mm, 20 mm, 30 mm]), size: 5 mm);

    export fn main(args: Array<Text>) -> Int {
%(prints)s
        io.print("mesh " + text(meshed.node_count) + " " + text(meshed.element_count));
        return 0;
    }
}
"""
CAD = """@cad
module reference {
    import std.cad as cad;

%s
}
"""


def solid_source() -> str:
    solids = "\n".join(f"    export const {n} = solid.volume({s});" for n, (s, _) in PARTS.items())
    prints = "\n".join(f'        io.print("{n} " + text({n} / 1 [mm^3], digits: 6));' for n in PARTS)
    return SOURCE % {"solids": solids, "prints": prints}


def values(src: str) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "x.dp"
        path.write_text(src, encoding="utf-8")
        r = check_file(path)
        if not r.ok:
            raise AssertionError([d.render() for d in r.diags])
        out = evaluate(r)
        if r.diags.has_errors:
            raise AssertionError([d.render() for d in r.diags])
        return {s.name: v for s, v in out.values}


@unittest.skipUnless(HAVE_GMSH and shutil.which("g++"), "needs Gmsh (pip install gmsh) and g++")
class Solid(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        clibs.setup_gmsh()
        cls.got = values(solid_source())

    def test_measures(self):
        got = self.got
        self.assertAlmostEqual(got["block"].n, 6000e-9, delta=1e-17)
        self.assertAlmostEqual(got["block_area"].n, 2200e-6, delta=1e-15)
        self.assertEqual([round(c.n * 1000, 9) for c in got["moved_centre"]], [5.0, 0.0, -2.0])
        self.assertEqual([round(c.n * 1000, 6) for c in got["ball_bounds"].fields["low"]], [-3.0] * 3)
        self.assertAlmostEqual(got["cube_mass"].n, 0.0027, delta=1e-15)
        self.assertAlmostEqual(got["plate"].n * 1e9, 14400 - 4 * (25 - 25 * 3.141592653589793 / 4) * 6, delta=1e-6)

    @unittest.skipUnless(HAVE_CQ, "needs CadQuery for std.cad")
    def test_as_std_cad_gives(self):
        reference = values(CAD % "\n".join(f"    export const {n} = cad.volume({c});" for n, (_, c) in PARTS.items()))
        for n in PARTS:
            with self.subTest(part=n):
                self.assertAlmostEqual(self.got[n].n / reference[n].n, 1.0, delta=1e-9)

    def test_a_mesh(self):
        mesh = self.got["meshed"].fields
        self.assertGreater(len(mesh["elements"]), 100)
        self.assertTrue(all(len(e) == 10 for e in mesh["elements"]))
        self.assertEqual(len(mesh["positions"]), len(mesh["nodes"]))
        known = {n.n for n in mesh["nodes"]}
        self.assertTrue(all(n.n in known for e in mesh["elements"] for n in e))
        corners = [[round(c.n * 1000, 9) for c in p] for p in mesh["positions"]]
        self.assertTrue(all(abs(x) <= 5 and abs(y) <= 10 and abs(z) <= 15 for x, y, z in corners))

    @unittest.skipUnless(HAVE_CQ, "needs CadQuery to read the STEP file back")
    def test_written_files(self):
        import cadquery as cq

        with tempfile.TemporaryDirectory() as tmp:
            step, stl = (Path(tmp) / "plate.step").as_posix(), (Path(tmp) / "plate.stl").as_posix()
            got = values(f"""module w {{
    import std.solid as solid;
    const plate = solid.fillet(solid.box(size: [60 mm, 40 mm, 6 mm]), edges: "vertical", radius: 5 mm);
    export const s = solid.write(plate, "{step}");
    export const t = solid.write(plate, "{stl}");
    export const bad = solid.write(plate, "x.obj");
}}
""")
            self.assertFalse(got["bad"].ok)
            self.assertEqual(got["bad"].value, "write a .step, .stp, .brep or .stl file, not x.obj")
            volume = cq.importers.importStep(step).val().Volume()
            self.assertTrue(Path(stl).read_bytes().startswith(b"solid"))
        self.assertAlmostEqual(volume, self.got["plate"].n * 1e9, delta=1e-6)

    def test_a_program_gives_the_same(self):
        from daponte import native

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "compared.dp"
            src.write_text(solid_source(), encoding="utf-8")
            exe = native.build(src, Path(tmp) / "out", "compared")
            run = subprocess.run([str(exe)], capture_output=True, timeout=600, env=dict(os.environ))
        self.assertEqual(run.returncode, 0, run.stderr)
        lines = run.stdout.decode("utf-8").splitlines()
        mesh = self.got["meshed"].fields
        self.assertEqual(lines.pop(), f"mesh {len(mesh['nodes'])} {len(mesh['elements'])}")
        self.assertEqual(len(lines), len(PARTS))
        for line in lines:
            name, value = line.split(" ", 1)
            with self.subTest(part=name):
                self.assertAlmostEqual(float(value.split()[0]) / (self.got[name].n * 1e9), 1.0, delta=1e-5)


if __name__ == "__main__":
    unittest.main()
