"""Item 193b: both compilers write the same STL. On a face whose mesh points form a regular grid in its parameters
(a revolved face: the turbojet's bellmouth, a torus) every cell is a rectangle there, both of its diagonals are as
good, and Open CASCADE's mesher takes one by its own last bits. The Open CASCADE inside Gmsh (the native compiler's)
and CadQuery's took different ones on a third of a torus's cells: the same 7,686 points, different triangles, and
PrusaSlicer timed the print 35 s apart. Both STL writers now settle every tied diagonal the same way and write the
triangles in one order (std_cad.write_stl, runtime/vy_occt.h)."""
import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

from daponte.cli import main as cli_main

try:
    import cadquery as cq

    HAVE_CQ = True
except ImportError:
    HAVE_CQ = False

SOURCE = """module t {
    export @cad module c {
        import std.cad as cad;
        // the turbojet's bellmouth lip: two toroidal faces, a cylinder and three flat rings
        export const lip = cad.revolve(cad.outline(start: [23.4 mm, 0 mm], segments: [
            cad.line(to: [44 mm, 0 mm]), cad.line(to: [44 mm, 2 mm]), cad.line(to: [27.4 mm, 2 mm]),
            cad.arc(to: [38 mm, 14 mm], through: [30.4 mm, 9.4 mm]), cad.line(to: [36 mm, 14 mm]),
            cad.arc(to: [23.4 mm, 0 mm], through: [28.5 mm, 11 mm])]));
    }
}
"""


def lip_faces():
    """The lip's faces meshed as the STL writer meshes them: (points, (u, v), triangles) for each face."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    shape = (cq.Workplane("XZ").moveTo(23.4, 0).lineTo(44, 0).lineTo(44, 2).lineTo(27.4, 2)
             .threePointArc((30.4, 9.4), (38, 14)).lineTo(36, 14).threePointArc((28.5, 11), (23.4, 0)).close()
             .revolve(360, (0, 0, 0), (0, 1, 0))).val().wrapped
    BRepMesh_IncrementalMesh(shape, 0.01, True, 0.1, True)
    faces = []
    ex = TopExp_Explorer(shape, TopAbs_FACE)
    while ex.More():
        poly = BRep_Tool.Triangulation_s(TopoDS.Face_s(ex.Current()), TopLoc_Location())
        n = poly.NbNodes()
        xyz = [None] + [(poly.Node(i).X(), poly.Node(i).Y(), poly.Node(i).Z()) for i in range(1, n + 1)]
        uv = [None] + [(poly.UVNode(i).X(), poly.UVNode(i).Y()) for i in range(1, n + 1)]
        tris = [list(poly.Triangle(i).Get()) for i in range(1, poly.NbTriangles() + 1)]
        faces.append((xyz, uv, tris))
        ex.Next()
    return faces


def other_diagonals(xyz, uv, tris):
    """The same face with every tied cell split along its other diagonal (what the other mesher might take)."""
    from daponte.std_cad import _uv_angle

    tris = [list(t) for t in tris]
    edges = {}
    for k, t in enumerate(tris):
        for e in range(3):
            a, b = t[e], t[(e + 1) % 3]
            edges.setdefault((min(a, b), max(a, b)), []).append(k)
    turned, flips = set(), 0
    for (a, b), ks in edges.items():
        if len(ks) != 2 or ks[0] in turned or ks[1] in turned:
            continue
        k1, k2 = ks
        c = [x for x in tris[k1] if x not in (a, b)][0]
        d = [x for x in tris[k2] if x not in (a, b)][0]
        now = min(_uv_angle(uv[a], uv[b], uv[c]), _uv_angle(uv[a], uv[b], uv[d]))
        other = min(_uv_angle(uv[c], uv[d], uv[a]), _uv_angle(uv[c], uv[d], uv[b]))
        if c == d or abs(other - now) > 1e-9:
            continue
        i = tris[k1].index(c)
        x, y = tris[k1][(i + 1) % 3], tris[k1][(i + 2) % 3]
        tris[k1], tris[k2] = [c, x, d], [d, y, c]
        turned.update((k1, k2))
        flips += 1
    return tris, flips


def as_set(tris):
    return {frozenset(t) for t in tris}


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class TiedDiagonals(unittest.TestCase):
    def test_either_diagonal_settles_the_same(self):
        from daponte.std_cad import _ties_settled

        flipped_total = 0
        for xyz, uv, tris in lip_faces():
            other, flips = other_diagonals(xyz, uv, tris)
            flipped_total += flips
            self.assertEqual(as_set(_ties_settled(xyz, uv, tris)), as_set(_ties_settled(xyz, uv, other)))
        self.assertGreater(flipped_total, 1000)  # the lip's tori are mostly tied cells

    def test_the_check_fails_without_settling(self):
        # the planted fault: the meshes as the two meshers might give them, nothing settled, are told apart
        differ = 0
        for xyz, uv, tris in lip_faces():
            other, flips = other_diagonals(xyz, uv, tris)
            differ += len(as_set(tris) ^ as_set(other))
        self.assertGreater(differ, 2000)

    def test_the_winding_is_kept(self):
        from daponte.std_cad import _ties_settled

        def normal(xyz, t):
            a, b, c = (xyz[i] for i in t)
            u = [b[k] - a[k] for k in range(3)]
            v = [c[k] - a[k] for k in range(3)]
            return (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])

        for xyz, uv, tris in lip_faces():
            other, _ = other_diagonals(xyz, uv, tris)
            before = sum(normal(xyz, t)[1] for t in tris)  # the face's facing, summed
            after = sum(normal(xyz, t)[1] for t in _ties_settled(xyz, uv, other))
            self.assertGreater(before * after, -1e-9)

    @unittest.skipUnless(shutil.which("g++"), "the native compiler needs g++")
    def test_both_compilers_write_the_same_file(self):
        import helpers

        if helpers.meshes_alike():
            self.skipTest(helpers.meshes_alike())
        files = []
        for native in (True, False):
            with tempfile.TemporaryDirectory() as d:
                src = Path(d) / "t.dp"
                src.write_text(SOURCE, encoding="utf-8")
                out = Path(d) / "out"
                args = ["build", str(src), "--out", str(out)] + ([] if native else ["--python"])
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    try:
                        rc = cli_main(args)
                    except SystemExit as e:
                        rc = e.code
                self.assertIn(rc, (0, None))
                files.append(next(out.glob("*lip.stl")).read_bytes())
        self.assertGreater(len(files[0]), 700000)
        self.assertEqual(files[0], files[1])


if __name__ == "__main__":
    unittest.main()
