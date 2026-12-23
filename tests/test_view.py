"""`daponte view`: a part or assembly as one self-contained 3D page, from the model itself."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOREARM = ROOT / "examples" / "forearm"

try:
    import cadquery  # noqa: F401

    HAVE_CQ = True
except ImportError:
    HAVE_CQ = False


def view(*args):
    return subprocess.run([sys.executable, "-m", "daponte", "view", *args, "--no-open"], capture_output=True, text=True,
                          encoding="utf-8", env={**os.environ, "PYTHONPATH": str(ROOT / "src")})


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class View(unittest.TestCase):
    def test_a_package_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = view(str(FOREARM), "--export", "parts.forearm", "--out", tmp)
            self.assertEqual(p.returncode, 0, p.stderr)
            page = (Path(tmp) / "parts_forearm.view.html").read_text(encoding="utf-8")
            self.assertTrue(page.startswith("<!doctype html>"))
            self.assertIn("parts.forearm", page)
            self.assertNotIn("<script src", page)  # self-contained: nothing fetched
            self.assertIn("triangles", p.stdout)

    def test_an_unknown_export(self):
        p = view(str(FOREARM), "--export", "nothing_here")
        self.assertEqual(p.returncode, 1)
        self.assertIn("there are:", p.stderr)  # lists what can be viewed


class Page(unittest.TestCase):
    def test_one_mesh_per_instance(self):
        from daponte import viewer

        box = ((0.0, 0.0, 0.0), (10.0, 20.0, 30.0))
        parts = [{"name": n, "colour": c, "metal": 0.0, "rough": 0.5, "material": m, "kind": "", "mass": 10.0,
                  "pos": "", "nor": "", "edges": "", "triangles": 2, "bbox": box}
                 for n, c, m in (("base", "#e8762d", "PETG (bulk)"), ("servo", "#26272b", "servo: black case"))]
        page = viewer.html("robot", "assembly of 2 parts", parts)
        self.assertIn("10 × 20 × 30 mm", page)
        self.assertEqual(page.count('class="row"'), 2)
        self.assertIn("20 g", page)  # the parts' total mass

    def test_parts_look_like_their_material(self):
        from daponte import viewer

        self.assertEqual(viewer.look("aluminum 6061-T6")[3], "aluminium")
        self.assertEqual(viewer.look("servo: black case")[3], "black plastic")
        self.assertEqual(viewer.look("PETG (bulk)")[3], "printed plastic")
        self.assertEqual(viewer.look("unobtainium")[3], "")
        self.assertEqual(viewer.look("stainless steel 304, annealed")[3], "stainless steel")  # not black-oxide
        self.assertEqual(viewer.look("steel 1018, cold drawn")[3], "black-oxide steel")

    def test_studio_shading_and_png(self):
        from daponte import viewer

        part = {"name": "hub", "colour": "#d2d4d8", "metal": 1.0, "rough": 0.3, "material": "stainless steel 304",
                "kind": "", "mass": 10.0, "pos": "", "nor": "", "edges": "", "triangles": 2,
                "bbox": ((0.0, 0.0, 0.0), (10.0, 20.0, 30.0))}
        page = viewer.html("hub", "part", [part])
        self.assertIn('id="png"', page)          # saves the view for documents
        self.assertIn("toDataURL", page)
        self.assertIn("GGX", page)               # physically based highlights
        self.assertIn("soft box", page)          # under a studio's lights
        self.assertIn('id="occ" class="on"', page)  # ambient occlusion, on by default, can be turned off
        self.assertIn("WEBGL_depth_texture", page)  # from the scene's depth and its surfaces' own normals
        self.assertIn('occlusion") === "off"', page)  # and from the page's address, to compare
        self.assertIn("silhouettes", page)       # a curved face's outline, from steps in the same depth

    def test_surface_finishes(self):
        from daponte import viewer

        self.assertEqual(viewer.texture_of(viewer.look("PETG (bulk)")[3]), 1)          # print layers
        self.assertEqual(viewer.texture_of(viewer.look("cast aluminium A356")[3]), 2)  # casting grain
        self.assertEqual(viewer.texture_of("brushed"), 3)
        self.assertEqual(viewer.texture_of(viewer.look("aluminum 6061-T6")[3]), 0)     # machined: plain

    def test_anodised_and_cast_finishes(self):
        from daponte import viewer
        from daponte.std_material import MaterialVal

        red = MaterialVal("6061, anodised red", None, colour="#A3161B", finish="anodised")
        colour, metal, rough, label = viewer.look_of(red)
        self.assertEqual(colour, "#A3161B")  # the part's own colour, on a metal: anodising tints the metal
        self.assertGreater(metal, 0.5)
        self.assertEqual(viewer.texture_of(label), 0)
        cast = MaterialVal("A356, painted", None, colour="#2B2D31", finish="cast")
        self.assertEqual(viewer.texture_of(viewer.look_of(cast)[3]), 2)  # casting grain under any colour
        blue = MaterialVal("steel, painted", None, colour="#123E8C", finish="painted")
        colour, metal, rough, label = viewer.look_of(blue)
        self.assertEqual((colour, viewer.texture_of(label)), ("#123E8C", 4))  # flakes under a clear coat
        self.assertIn("painted metal: a glossy clear coat", viewer.PAGE)

    def test_boards_in_their_solder_mask_colour(self):
        from daponte import viewer

        self.assertEqual(viewer.look("circuit board: green solder mask")[0], "#1d5c34")
        self.assertEqual(viewer.look("circuit board: blue solder mask")[0], "#1b3f86")
        self.assertEqual(viewer.look("circuit board: black solder mask")[0], "#17191c")



@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class Threads(unittest.TestCase):
    def test_a_tapped_hole_shows_its_thread(self):
        # the wall of an M3 hole carries the helix: phase in turns, one turn per 0.5 mm along the axis and one round
        # it; the plain hole and the rest of the part carry none
        import base64
        import struct

        sys.path.insert(0, str(ROOT / "tests"))
        from helpers import values
        from daponte import viewer

        v = values("""module t { export @cad module c {
    import std.cad as cad;
    const plate = cad.translate(cad.box([30 mm, 20 mm, 10 mm]), z: 5 mm);
    const plain = cad.hole(plate, x: -8 mm, y: 0 mm, diameter: 3 mm, name: "p");
    export const part = cad.hole(plain, x: 8 mm, y: 0 mm, thread: "M3", depth: 6 mm, name: "t");
} }""")
        part = v["c.part"]
        [m] = viewer.meshes(part)
        pos = struct.unpack(f"<{len(base64.b64decode(m['pos'])) // 4}f", base64.b64decode(m["pos"]))
        thr = struct.unpack(f"<{len(base64.b64decode(m['thread'])) // 4}f", base64.b64decode(m["thread"]))
        self.assertEqual(len(thr) // 4, len(pos) // 3)
        marked = [(pos[3 * i:3 * i + 3], thr[4 * i:4 * i + 4]) for i in range(len(pos) // 3) if thr[4 * i + 2]]
        self.assertTrue(marked)
        for (x, y, z), (ax, ay, az, ph) in marked:
            self.assertAlmostEqual(((x - 8) ** 2 + y ** 2) ** 0.5, 1.25, places=2)  # on the tap drill's wall
            self.assertEqual((ax, ay, az), (0.0, 0.0, 1.0))
            self.assertGreaterEqual(z, 4.0 - 1e-6)  # only as deep as the thread
        # within a triangle the phase moves smoothly: no jump at half a turn
        for i in range(0, len(pos) // 3, 3):
            p3 = [thr[4 * (i + k) + 3] for k in range(3) if thr[4 * (i + k) + 2]]
            if len(p3) == 3:
                self.assertLess(max(p3) - min(p3), 0.5)
        plain = viewer.meshes(v["c.plain"])[0]
        self.assertEqual(plain["thread"], "")  # no tapped hole, no buffer

    def test_tangent_edges_removed(self):
        # as a CAD tool draws a shaded model: creases only, no seams and no lines where a fillet runs on smoothly
        import cadquery as cq
        from daponte.viewer import _sharp_edges

        self.assertEqual(len(_sharp_edges(cq.Workplane().box(20, 10, 5).val())), 12)
        rounded = cq.Workplane().box(20, 10, 5).edges("|Z").fillet(2).val()
        self.assertEqual(len(_sharp_edges(rounded)), 16)  # the top and bottom outlines, lines and arcs
        self.assertEqual(len(_sharp_edges(cq.Workplane().cylinder(10, 5).val())), 2)  # its two rims, no seam
        self.assertEqual(_sharp_edges(cq.Workplane().box(20, 10, 5).fillet(1).val()), [])  # all smooth

    def test_the_page_draws_threads(self):
        from daponte import viewer

        part = {"name": "p", "colour": "#888888", "metal": 0.0, "rough": 0.5, "material": "m", "kind": "", "mass": 1.0,
                "pos": "", "nor": "", "edges": "", "triangles": 0, "bbox": ((0.0, 0.0, 0.0), (1.0, 1.0, 1.0)),
                "thread": ""}
        page = viewer.html("t", "", [part])
        self.assertIn("attribute vec4 t", page)
        self.assertIn("sin(6.2832 * wt.w)", page)


if __name__ == "__main__":
    unittest.main()
