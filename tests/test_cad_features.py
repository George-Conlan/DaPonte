"""std.cad sketches and features (roadmap item 35; spec 7.3, 9.2): extrude, revolve, pocket, slot,
fillet and chamfer on chosen edges. Skipped without CadQuery."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

from daponte import std_cad


def codes(src: str, evaluate_too: bool = False) -> list[str]:
    r = check_text(src)
    if r.ok and evaluate_too:
        evaluate(r)
    return r.diags.codes()


def cad(body: str) -> str:
    return wrap("@cad module parts {\nimport std.cad as cad;\n" + body + "\n}")


PLATE = "const plate = cad.extrude(cad.rect(120 mm, 40 mm), 8 mm);\n"


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Sketches(unittest.TestCase):
    def test_extrude_rect_and_circle(self):
        v = values(cad(PLATE + "export const a = cad.volume(plate);\n"
                       "export const b = cad.volume(cad.extrude(cad.circle(10 mm), 5 mm));"))
        self.assertAlmostEqual(v["parts.a"].n * 1e9, 120 * 40 * 8, places=3)
        self.assertAlmostEqual(v["parts.b"].n * 1e9, math.pi * 100 * 5, places=2)

    def test_extrude_polygon(self):
        v = values(cad("export const t = cad.volume(cad.extrude(cad.polygon("
                       "[[0 mm, 0 mm], [40 mm, 0 mm], [0 mm, 30 mm]]), 10 mm));"))
        self.assertAlmostEqual(v["parts.t"].n * 1e9, 0.5 * 40 * 30 * 10, places=3)

    def test_revolve_a_rectangle_makes_a_cylinder(self):
        v = values(cad("export const c = cad.volume(cad.revolve(cad.rect(10 mm, 20 mm, x: 5 mm, y: 10 mm)));\n"
                       "export const half = cad.volume(cad.revolve(cad.rect(10 mm, 20 mm, x: 5 mm, y: 10 mm), "
                       "angle: 180 deg));"))
        self.assertAlmostEqual(v["parts.c"].n * 1e9, math.pi * 100 * 20, places=1)
        self.assertAlmostEqual(v["parts.half"].n * 1e9, math.pi * 100 * 10, places=1)

    def test_revolve_profile_crossing_the_axis(self):
        r = check_text(cad("export const c = cad.revolve(cad.rect(10 mm, 20 mm));"))
        self.assertTrue(r.ok)
        self.assertEqual(codes(cad("export const c = cad.revolve(cad.rect(10 mm, 20 mm));"), evaluate_too=True),
                         ["CAD_INVALID"])

    def test_polygon_points_need_two_lengths(self):
        self.assertEqual(codes(cad("const s = cad.polygon([[0 mm, 0 mm, 0 mm], [1 mm, 0 mm, 0 mm]]);")),
                         ["TYPE_MISMATCH"])
        self.assertEqual(codes(cad("const s = cad.polygon([0 mm, 1 mm]);")), ["TYPE_MISMATCH"])

    def test_degenerate_polygon(self):
        self.assertEqual(codes(cad("export const s = cad.polygon([[0 mm, 0 mm], [1 mm, 0 mm], [2 mm, 0 mm]]);"),
                               evaluate_too=True), ["CAD_INVALID"])

    def test_sketch_is_not_a_part(self):
        self.assertEqual(codes(cad("const v = cad.volume(cad.rect(1 mm, 1 mm));")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(cad(PLATE + "const v = cad.extrude(plate, 1 mm);")), ["TYPE_MISMATCH"])


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Features(unittest.TestCase):
    def test_pocket_and_its_dimensions(self):
        v = values(cad(PLATE + "export const p = cad.pocket(plate, cad.rect(30 mm, 20 mm, x: -30 mm), "
                               "name: \"tray\", depth: 3 mm ± 0.1 mm);\n"
                               "export const vol = cad.volume(p);\nexport const d = p.features.tray.depth;\n"
                               "export const w = p.features.tray.width;\nexport const x = p.features.tray.x;"))
        self.assertAlmostEqual(v["parts.vol"].n * 1e9, 120 * 40 * 8 - 30 * 20 * 3, places=2)
        self.assertAlmostEqual(v["parts.d"].n, 0.003)
        self.assertTrue(v["parts.d"].c)  # the depth keeps its tolerance
        self.assertAlmostEqual(v["parts.w"].n, 0.030)
        self.assertAlmostEqual(v["parts.x"].n, -0.030)

    def test_through_pocket(self):
        v = values(cad(PLATE + "export const p = cad.pocket(plate, cad.circle(5 mm), name: \"window\");\n"
                               "export const d = p.features.window.depth;"))
        self.assertAlmostEqual(v["parts.d"].n, 0.008)

    def test_pocket_deeper_than_part(self):
        self.assertEqual(codes(cad(PLATE + "export const p = cad.pocket(plate, cad.circle(5 mm), name: \"w\", "
                                           "depth: 9 mm);"), evaluate_too=True), ["FEATURE_INVALID"])

    def test_pocket_that_misses_the_part(self):
        self.assertEqual(codes(cad(PLATE + "export const p = cad.pocket(plate, cad.circle(5 mm, x: 300 mm), "
                                           "name: \"w\");"), evaluate_too=True), ["FEATURE_INVALID"])

    def test_slot(self):
        v = values(cad(PLATE + "export const s = cad.slot(plate, x: 30 mm, y: 0 mm, length: 30 mm, width: 6 mm, "
                               "name: \"adjust\");\nexport const vol = cad.volume(s);\n"
                               "export const L = s.features.adjust.length;"))
        removed = ((30 - 6) * 6 + math.pi * 9) * 8
        self.assertAlmostEqual(v["parts.vol"].n * 1e9, 120 * 40 * 8 - removed, places=1)
        self.assertAlmostEqual(v["parts.L"].n, 0.030)

    def test_feature_kinds_are_checked_statically(self):
        src = cad(PLATE + "const s = cad.slot(plate, x: 0 mm, y: 0 mm, length: 20 mm, width: 6 mm, name: \"a\");\n"
                          "const d = s.features.a.diameter;")
        r = check_text(src)
        self.assertEqual(r.diags.codes(), ["MEMBER_UNDEFINED"])
        self.assertIn("a slot has x, y, width, length, depth", r.diags.items[0].message)

    def test_duplicate_feature_names_across_kinds(self):
        src = cad(PLATE + "const a = cad.pocket(plate, cad.circle(5 mm), name: \"cut\");\n"
                          "const b = cad.slot(a, x: 30 mm, y: 0 mm, length: 20 mm, width: 6 mm, name: \"cut\");")
        self.assertEqual(codes(src), ["FEATURE_DUPLICATE"])

    def test_features_survive_translate(self):
        v = values(cad(PLATE + "const s = cad.slot(plate, x: 30 mm, y: 0 mm, length: 20 mm, width: 6 mm, name: \"a\");\n"
                               "const m = cad.translate(s, x: 10 mm);\n"
                               "export const r = cad.chamfer(m, edges: m.features.a, size: 0.5 mm);\n"
                               "export const x = r.features.a.x;"))
        self.assertAlmostEqual(v["parts.x"].n, 0.040)


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Edges(unittest.TestCase):
    BORED = PLATE + "const b = cad.hole(plate, x: 0 mm, y: 0 mm, diameter: 8 mm, name: \"bore\");\n"

    def test_chamfer_only_the_bore(self):
        v = values(cad(self.BORED + "export const c = cad.chamfer(b, edges: b.features.bore, size: 0.5 mm);\n"
                                    "export const before = cad.volume(b);\nexport const after = cad.volume(c);"))
        removed = (v["parts.before"].n - v["parts.after"].n) * 1e9
        # top and bottom rims, each 0.5 x 0.5 mm / 2 around a 4 mm bore: 2 * (2 * pi * 4.17 * 0.125) = 6.5 mm^3
        self.assertGreater(removed, 6.0)
        self.assertLess(removed, 7.0)  # nothing else was chamfered

    def test_fillet_vertical_edges(self):
        v = values(cad(PLATE + "export const f = cad.fillet(plate, edges: \"vertical\", radius: 3 mm);\n"
                               "export const vol = cad.volume(f);"))
        corner = (9 - math.pi * 9 / 4) * 8
        self.assertAlmostEqual(v["parts.vol"].n * 1e9, 120 * 40 * 8 - 4 * corner, places=1)

    def test_fillet_top_edges(self):
        v = values(cad(PLATE + "export const f = cad.fillet(plate, edges: \"top\", radius: 1 mm);\n"
                               "export const vol = cad.volume(f);"))
        self.assertLess(v["parts.vol"].n * 1e9, 120 * 40 * 8)

    def test_a_chamfer_of_two_distances_and_of_a_distance_and_an_angle(self):
        v = values(cad("const box = cad.extrude(cad.rect(20 mm, 20 mm), 10 mm);\n"
                       'export const two = cad.volume(cad.chamfer(box, edges: cad.edges_at(points: [[10 mm, 0 mm, '
                       '10 mm]]), size: 2 mm, size2: 4 mm, on: "+z"));\n'
                       'export const flat = cad.volume(cad.chamfer(box, edges: cad.edges_at(points: [[10 mm, 0 mm, '
                       '10 mm]]), size: 2 mm, angle: 30 deg, on: "+z"));'))
        self.assertAlmostEqual(v["parts.two"].n * 1e9, 4000 - 2 * 4 / 2 * 20, places=6)  # 2 mm on top, 4 mm down
        self.assertAlmostEqual(v["parts.flat"].n * 1e9, 4000 - 2 * 2 * math.tan(math.radians(30)) / 2 * 20, places=6)

    def test_an_uneven_chamfer_needs_on(self):
        src = cad("const box = cad.extrude(cad.rect(20 mm, 20 mm), 10 mm);\n"
                  'export const c = cad.chamfer(box, edges: "top", size: 2 mm, size2: 4 mm);')
        self.assertEqual(codes(src, evaluate_too=True), ["CAD_INVALID"])

    def test_both_compilers_make_the_same_uneven_chamfers(self):
        """The native compiler builds chamfers of two distances and of a distance and an angle as Python does
        (Open CASCADE's BRepFilletAPI_MakeChamfer either way); skipped when the native compiler is not built."""
        import contextlib
        import io
        import shutil
        import sys
        import tempfile
        from pathlib import Path

        from daponte import clibs, native
        from daponte.cli import main as cli_main

        exe = ".exe" if sys.platform == "win32" else ""
        built = native.home() / native.key()
        if not (shutil.which("g++") and clibs.occt_ready() and (built / f"daponte{exe}").is_file()
                and (built / f"cadwork{exe}").is_file()):
            self.skipTest("the native compiler and its CAD worker are not built")
        src = ("module t {\nexport @cad module parts {\n    import std.cad as cad;\n"
               "    const box = cad.extrude(cad.rect(20 mm, 20 mm), 10 mm);\n"
               '    export const two = cad.volume(cad.chamfer(box, edges: "bottom", size: 2 mm, size2: 4 mm, on: "-z"));\n'
               '    export const flat = cad.volume(cad.chamfer(box, edges: "top", size: 2 mm, angle: 30 deg, on: "+z"));\n'
               "    export const side = cad.volume(cad.chamfer(box, edges: cad.edges_at(points: [[10 mm, 0 mm, 10 mm]]), "
               'size: 2 mm, size2: 4 mm, on: "+x"));\n'
               '    export const named = cad.chamfer(box, edges: "vertical", size: 3 mm, angle: 60 deg, on: "+y", '
               'name: "corners");\n}\n}\n')
        bad = ("module t {\nexport @cad module parts {\n    import std.cad as cad;\n"
               "    const box = cad.extrude(cad.rect(20 mm, 20 mm), 10 mm);\n"
               '    export const c = cad.chamfer(box, edges: "top", size: 2 mm, angle: 95 deg, on: "+z");\n}\n}\n')
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in (("chamfers.dp", src), ("steep.dp", bad)):
                f = Path(tmp) / name
                f.write_text(text, encoding="utf-8")
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = cli_main(["eval", "--python", str(f)])
                got = native.evaluate(f)
                with self.subTest(source=name):
                    if name == "chamfers.dp":
                        self.assertEqual((got.code, got.out), (code, out.getvalue()), got.errors)
                        self.assertIn("parts.two   = 3.70133 cm^3", got.out)
                    else:
                        self.assertNotEqual(got.code, 0)
                        self.assertIn("CAD_INVALID", got.errors)
                        self.assertIn("a chamfer's angle must be between 0 and 90 deg, found 95 deg", got.errors)
                        self.assertIn("a chamfer's angle must be between 0 and 90 deg, found 95 deg", err.getvalue())

    def test_edges_must_be_named(self):
        r = check_text(cad(PLATE + "const f = cad.fillet(plate, edges: \"left\", radius: 1 mm);"))
        self.assertEqual(r.diags.codes(), ["EDGE_SELECTION_INVALID"])

    def test_P05_edges_of_another_parts_feature(self):
        src = cad(self.BORED + "const other = cad.hole(plate, x: 30 mm, y: 0 mm, diameter: 4 mm, name: \"pin\");\n"
                               "const f = cad.chamfer(b, edges: other.features.pin, size: 0.5 mm);")
        self.assertEqual(codes(src), ["FEATURE_REFERENCE_INVALID"])

    def test_cnc_cannot_drill_a_slot(self):
        src = wrap(f"""@cad module parts {{
import std.cad as cad;
{PLATE.replace("const plate", "export const plate")}
export const s = cad.slot(plate, x: 0 mm, y: 0 mm, length: 20 mm, width: 6 mm, name: "a");
}}
@fabricate(process: cnc) module mill {{
import std.cnc as cnc;
const t = cnc.drill_bit(number: 1, diameter: 6 mm);
const step = cnc.drill(parts.s.features.a, t);
}}""")
        self.assertEqual(codes(src), ["TYPE_MISMATCH"])

    def test_impossible_fillet(self):
        self.assertEqual(codes(cad(PLATE + "export const f = cad.fillet(plate, edges: \"top\", radius: 25 mm);"),
                               evaluate_too=True), ["CAD_OPERATION_FAILED"])



@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class NamedRounds(unittest.TestCase):
    """Roadmap item 191h: a fillet or chamfer given a name is a feature of the part, so later steps can refer to it,
    and `daponte import` names each one it writes."""

    SRC = (PLATE + 'const r = cad.fillet(plate, edges: "vertical", radius: 4 mm, name: "corners");\n'
           'export const c = cad.chamfer(r, edges: "top", size: 0.8 mm, name: "top_edge");\n'
           "export const rad = c.features.corners.radius;\n"
           "export const sz = c.features.top_edge.size;\n"
           'export const plain = cad.fillet(plate, edges: "vertical", radius: 4 mm);\n')

    def test_the_named_round_is_a_feature_with_its_size(self):
        v = values(cad(self.SRC))
        self.assertAlmostEqual(v["parts.rad"].n, 0.004, places=12)
        self.assertAlmostEqual(v["parts.sz"].n, 0.0008, places=12)
        self.assertEqual(sorted(v["parts.c"].features), ["corners", "top_edge"])
        self.assertEqual(sorted(v["parts.plain"].features), [])  # no name, no feature
        self.assertAlmostEqual(v["parts.c"].features["corners"].radius.n, 0.004, places=12)

    def test_a_fillet_has_a_radius_and_nothing_else(self):
        self.assertIn("MEMBER_UNDEFINED", codes(cad(self.SRC + "export const bad = c.features.corners.diameter;")))
        self.assertIn("MEMBER_UNDEFINED", codes(cad(self.SRC + "export const bad = c.features.top_edge.radius;")))

    def test_a_name_used_twice_is_refused(self):
        self.assertIn("FEATURE_DUPLICATE", codes(cad(self.SRC + 'export const again = cad.fillet(c, edges: "bottom", '
                                                             'radius: 1 mm, name: "corners");')))
        self.assertIn("FEATURE_DUPLICATE", codes(cad(PLATE + 'const h = cad.hole(plate, x: 0 mm, y: 0 mm, diameter: 5 mm, '
                                                     'name: "a");\nexport const f = cad.chamfer(h, edges: "top", '
                                                     'size: 1 mm, name: "a");')))


if __name__ == "__main__":
    unittest.main()
