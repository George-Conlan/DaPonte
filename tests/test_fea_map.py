"""The whole-assembly stress map: a moment and a part's own weight as FEA loads (fea.moment, fea.gravity), an
assembly turned to a pose (asm.pose), and several studies placed in it on one scale (fea.map)."""

import math
import unittest
from pathlib import Path

from helpers import check_text, evaluate

from daponte import fea_view
from daponte import std_fea as F

try:
    import cadquery  # noqa: F401

    HAVE_CQ = True
except ImportError:
    HAVE_CQ = False


class Moment(unittest.TestCase):
    def test_a_couple_with_no_net_force(self):
        mesh = {"nodes": {1: (0.0, 0.0, 0.0), 2: (10.0, 0.0, 0.0), 3: (10.0, 10.0, 0.0), 4: (0.0, 10.0, 0.0),
                          5: (5.0, 5.0, 3.0)}}
        cl: dict = {}
        F._spread_moment(mesh, {1, 2, 3, 4, 5}, (0.5, -1.0, 2.0), cl)
        c = [sum(mesh["nodes"][n][i] for n in range(1, 6)) / 5 for i in range(3)]
        net = [sum(cl.get((n, d), 0.0) for n in range(1, 6)) for d in (1, 2, 3)]
        for x in net:
            self.assertAlmostEqual(x, 0.0, places=9)
        m = [0.0, 0.0, 0.0]
        for n in range(1, 6):
            r = [mesh["nodes"][n][i] - c[i] for i in range(3)]
            f = [cl.get((n, d), 0.0) for d in (1, 2, 3)]
            m[0] += r[1] * f[2] - r[2] * f[1]
            m[1] += r[2] * f[0] - r[0] * f[2]
            m[2] += r[0] * f[1] - r[1] * f[0]
        for got, want in zip(m, (500.0, -1000.0, 2000.0)):  # N mm
            self.assertAlmostEqual(got, want, places=6)

    def test_a_line_has_no_moment_about_itself(self):
        mesh = {"nodes": {1: (0.0, 0.0, 0.0), 2: (10.0, 0.0, 0.0), 3: (20.0, 0.0, 0.0)}}
        with self.assertRaises(F.FeaError):
            F._spread_moment(mesh, {1, 2, 3}, (1.0, 0.0, 0.0), {})

    def test_the_loads_check(self):
        src = '''module t { export @test module c {
    import std.fea as fea;
    export const m = fea.moment(on: "+x 10 mm", moment: [0 [N*m], 0 [N*m], -1.5 [N*m]]);
    export const g = fea.gravity([0 [m/s^2], -9.81 [m/s^2], 0 [m/s^2]]);
} }'''
        r = check_text(src)
        self.assertTrue(r.ok, r.diags.codes())
        bad = check_text(src.replace("[0 [N*m], 0 [N*m], -1.5 [N*m]]", "[0 N, 0 N, 1 N]"))
        self.assertIn("TYPE_MISMATCH", bad.diags.codes())


HEAD = '''module t { export @cad module c {
    import std.cad as cad;
    import std.assembly as asm;
    import std.material as mat;
    const pla = mat.material(name: "pla", density: 1240 [kg/m^3]);
    const bar = mat.assign(cad.translate(cad.box(size: [40 mm, 10 mm, 10 mm]), x: 20 mm), pla);
    const parts = asm.assembly([asm.place(bar, id: "a"), asm.place(bar, id: "b", at: [45 mm, 0 mm, 0 mm])]);
    export const arm = asm.posable(parts, joints: [
        asm.joint(name: "base", at: [0 mm, 0 mm, 0 mm], axis: [0, 0, 1], parts: ["a"], range: [-90 deg, 90 deg]),
        asm.joint(name: "elbow", at: [45 mm, 0 mm, 0 mm], axis: [0, 0, 1], parts: ["b"], parent: "base",
                  range: [-90 deg, 90 deg])]);
'''


def run(body):
    r = check_text(HEAD + body + "\n} }")
    if not r.ok:
        return None, r.diags.codes()
    ev = evaluate(r)
    return ({s.qualified.split(".")[-1]: v for s, v in ev.values} if ev.ok else None), r.diags.codes()


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class Pose(unittest.TestCase):
    def test_turned(self):
        v, codes = run('export const bent = asm.pose(arm, joints: ["base", "elbow"], angles: [90 deg, 90 deg]);')
        self.assertEqual(codes, [])
        by = {i.id: i for i in v["bent"].instances}
        bb = by["a"].placed.shape.val().BoundingBox()  # the first bar now along +y
        self.assertAlmostEqual(bb.ymax, 40.0, places=4)
        bb = by["b"].placed.shape.val().BoundingBox()  # the second along -x from (0, 45)
        self.assertAlmostEqual(bb.xmin, -40.0, places=4)
        self.assertAlmostEqual(bb.ymin, 40.0, places=4)
        elbow = v["bent"].joints[1]  # the elbow moved with the base, its range shifted
        self.assertAlmostEqual(elbow.at[1], 45.0, places=9)
        self.assertAlmostEqual(elbow.hi, 0.0, places=9)

    def test_refused(self):
        for body, words in (('["knee"], angles: [10 deg]', "no joint 'knee'"),
                            ('["base"], angles: [120 deg]', "outside"),
                            ('["base"], angles: [10 deg, 5 deg]', "one angle per joint")):
            v, codes = run(f"export const p = asm.pose(arm, joints: {body});")
            self.assertIsNone(v, body)


class _Level:
    extra = {"stress": 2.0, "disp": 0.1}


class _Study:
    kind, material, converged, yield_strength, location = "static", "PETG", True, 50e6, None
    fine = _Level()

    def __init__(self, s=2.0):
        mesh = {"nodes": {1: (0.0, 0.0, 0.0), 2: (10.0, 0.0, 0.0), 3: (0.0, 10.0, 0.0), 4: (0.0, 0.0, 10.0)},
                "tets": [(1, 2, 3, 4)]}
        self.field_data = (None, mesh, {1: 1, 2: 2, 3: 3, 4: 4}, {4: (0.0, 0.0, -0.1)}, {1: s}, {})

    def safety(self):
        return 25.0

    def report(self):
        return "static FEA"


class _Map:
    def __init__(self):
        turn = ((0.0, -1.0, 0.0, 100.0), (1.0, 0.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0))
        self.entries = [("a", F_IDENT, _Study(2.0)), ("b", turn, _Study(4.0))]
        self.assembly = type("A", (), {"instances": []})()

    def report(self):
        return "stress map of 2 parts"


F_IDENT = fea_view.IDENTITY


class Map(unittest.TestCase):
    def test_two_parts_on_one_scale(self):
        d = fea_view.map_data(_Map())
        self.assertEqual([r["name"] for r in d["parts"]], ["a", "b"])
        self.assertEqual(d["elements"], 2)
        import base64
        import struct

        xyz = struct.unpack("<24f", base64.b64decode(d["nodes"]))
        self.assertEqual(xyz[12:15], (100.0, 0.0, 0.0))  # b's first node, moved
        self.assertEqual(xyz[15:18], (100.0, 10.0, 0.0))  # b's (10, 0, 0), turned 90 deg about z
        page = fea_view.html("arm", _Map())
        self.assertIn("peak · safety · grey", page)


class Bands(unittest.TestCase):
    """The SolidWorks export's colour bands: triangles cut along the iso-lines, nothing lost."""

    def test_cut_along_the_levels(self):
        from daponte import fea_solidworks as FS

        s = _Study(2.0)
        groups, top, unit = FS.bands([("a", s, fea_view.IDENTITY)], count=4)
        self.assertEqual(unit, "MPa")
        area = sum(math.sqrt(FS._area2(t)) / 2 for g in groups for t in g[4])
        self.assertAlmostEqual(area, 50 + 50 + 50 + 50 * math.sqrt(3), places=6)  # the tet's four faces
        for name, band, lo, hi, tris in groups:
            self.assertLess(lo, hi)
            self.assertGreaterEqual(len(tris), FS.MIN_TRIANGLES)  # SolidWorks hangs on a one-triangle mesh

    def test_clip(self):
        from daponte import fea_solidworks as FS

        tri = [((0.0, 0.0, 0.0), 0.0), ((10.0, 0.0, 0.0), 10.0), ((0.0, 10.0, 0.0), 0.0)]
        above = FS._clip(tri, 5.0, True)
        below = FS._clip(tri, 5.0, False)
        self.assertTrue(all(v >= 5.0 for _, v in above))
        self.assertTrue(all(v <= 5.0 for _, v in below))
        self.assertEqual(len(above), 3)
        self.assertEqual(len(below), 4)

    def test_stl(self):
        import struct
        import tempfile

        from daponte import fea_solidworks as FS

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "b.stl"
            FS.write_stl(path, [((0, 0, 0), (1, 0, 0), (0, 1, 0)),
                                ((0, 0, 0), (1, 0, 0), (2, 0, 0))])  # a zero-area sliver, left out
            data = path.read_bytes()
            self.assertEqual(len(data), 84 + 50)
            self.assertEqual(struct.unpack("<I", data[80:84])[0], 1)
            self.assertEqual(struct.unpack("<3f", data[84:96]), (0.0, 0.0, 1.0))  # the normal
            FS.write_stl(path, [((10, 0, 5), (30, 0, 5), (10, 4, 9))])
            self.assertEqual(FS.stl_centre(path), (20.0, 2.0, 7.0))  # where SolidWorks' import puts the origin


OK, WHY = F.available()
RHO, E, L, H = 4430.0, 113.8e9, 0.100, 0.010  # a Ti-6Al-4V bar, 100 mm long, 10 mm square, held at one end
I = H ** 4 / 12


def bar(load: str) -> str:
    return f"""module t {{ export @cad module parts {{
    import std.cad as cad;
    import std.material as mat;
    export const bar = mat.assign(cad.translate(cad.box(size: [100 mm, 10 mm, 10 mm]), x: 50 mm),
                                  mat.named("ti-6al-4v"));
}}
export @test module check {{
    import std.fea as fea;
    export const s = fea.static(part: parts.bar, supports: ["-x"], loads: [{load}], mesh: 2.5 mm, levels: 1);
}} }}"""


@unittest.skipUnless(OK, WHY)
class Beam(unittest.TestCase):
    """A cantilever under its own weight and under an end moment, against beam theory."""

    def tip(self, load):
        r = check_text(bar(load))
        self.assertTrue(r.ok, r.diags.codes())
        ev = evaluate(r)
        self.assertTrue(ev.ok, [d.render() for d in r.diags])
        return {s.qualified.split(".")[-1]: v for s, v in ev.values}["s"].fine.extra["disp"] / 1000

    def test_its_own_weight(self):
        q = RHO * 9.81 * H * H
        want = q * L ** 4 / (8 * E * I)
        got = self.tip("fea.gravity([0 [m/s^2], 0 [m/s^2], -9.81 [m/s^2]])")
        self.assertAlmostEqual(got / want, 1.0, delta=0.06)

    def test_an_end_moment(self):
        m = 2.0  # N m about y: bends the bar in z
        want = m * L ** 2 / (2 * E * I)
        got = self.tip("fea.moment(on: \"+x\", moment: [0 [N*m], 2 [N*m], 0 [N*m]])")
        self.assertAlmostEqual(got / want, 1.0, delta=0.06)


if __name__ == "__main__":
    unittest.main()
