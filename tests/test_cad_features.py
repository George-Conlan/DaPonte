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

    def test_both_compilers_make_the_same_splines_with_end_directions(self):
        """The native compiler draws a spline's start and end directions as Python does (Open CASCADE's
        GeomAPI_Interpolate with the tangents scaled, through Gmsh or CadQuery); skipped when the native compiler is
        not built."""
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
               "    const bent = cad.outline(start: [0 mm, 0 mm], segments: [cad.line([40 mm, 0 mm]),\n"
               "        cad.spline([10 mm, 30 mm], through: [[30 mm, 20 mm], [22 mm, 26 mm]], start: [1, 1], end: [-3, 0]),\n"
               "        cad.tangent([0 mm, 20 mm])]);\n"
               "    const plain = cad.outline(start: [0 mm, 0 mm], segments: [cad.line([40 mm, 0 mm]),\n"
               "        cad.spline([10 mm, 30 mm], through: [[30 mm, 20 mm], [22 mm, 26 mm]]), cad.tangent([0 mm, 20 mm])]);\n"
               "    export const bent_v = cad.volume(cad.extrude(bent, 5 mm));\n"
               "    export const plain_v = cad.volume(cad.extrude(plain, 5 mm));\n"
               '    export const side_v = cad.volume(cad.extrude(cad.on(bent, plane: "xz"), 5 mm));\n'
               "    export const turned_v = cad.volume(cad.revolve(cad.outline(start: [5 mm, 0 mm], segments: [cad.line([20 mm, 0 mm]),\n"
               "        cad.spline([5 mm, 30 mm], through: [[15 mm, 15 mm]], start: [0, 1], end: [-1, 0])])));\n"
               "    const exact = cad.outline(start: [0 mm, 0 mm], segments: [cad.line([40 mm, 0 mm]),\n"
               "        cad.spline([10 mm, 30 mm], through: [[30 mm, 20 mm], [22 mm, 26 mm], [16 mm, 29 mm]], start: [10 mm, 40 mm], end: [-40 mm, 10 mm]),\n"
               "        cad.tangent([0 mm, 20 mm])]);\n"
               "    export const exact_v = cad.volume(cad.extrude(exact, 5 mm));\n"
               '    export const exact_side = cad.volume(cad.extrude(cad.on(exact, plane: "yz"), 5 mm));\n'
               "    export const bezier_v = cad.volume(cad.extrude(cad.outline(start: [0 mm, 0 mm], segments: [cad.line([40 mm, 0 mm]),\n"
               "        cad.spline([0 mm, 30 mm], start: [0 mm, 60 mm], end: [-60 mm, 0 mm])]), 5 mm));\n"
               "    export const exact_turned = cad.volume(cad.revolve(cad.outline(start: [5 mm, 0 mm], segments: [cad.line([20 mm, 0 mm]),\n"
               "        cad.spline([5 mm, 30 mm], through: [[15 mm, 15 mm]], start: [0 mm, 30 mm], end: [-30 mm, 0 mm])])));\n}\n}\n")
        bad = ("module t {\nexport @cad module parts {\n    import std.cad as cad;\n"
               "    export const s = cad.extrude(cad.outline(start: [0 mm, 0 mm], segments: [cad.line([40 mm, 0 mm]),\n"
               "        cad.spline([10 mm, 30 mm], start: [1, 1])]), 5 mm);\n}\n}\n")
        mixed = bad.replace("cad.spline([10 mm, 30 mm], start: [1, 1])", "cad.spline([10 mm, 30 mm], start: [1, 1], end: [1 mm, 0 mm])")
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in (("splines.dp", src), ("half.dp", bad), ("mixed.dp", mixed)):
                f = Path(tmp) / name
                f.write_text(text, encoding="utf-8")
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = cli_main(["eval", "--python", str(f)])
                got = native.evaluate(f)
                with self.subTest(source=name):
                    if name == "splines.dp":
                        self.assertEqual(code, 0, err.getvalue())
                        self.assertEqual((got.code, got.out), (code, out.getvalue()), got.errors)
                        self.assertNotEqual(got.out.split("bent_v")[1].split("\n")[0], got.out.split("plain_v")[1].split("\n")[0])
                    else:
                        why = ("a spline takes both end directions or neither" if name == "half.dp" else
                               "a spline's start and end are both directions (plain numbers) or both derivatives (lengths)")
                        self.assertNotEqual(got.code, 0)
                        self.assertIn(why, got.errors)
                        self.assertIn(why, err.getvalue())

    BSPLINES = ("    const wave = cad.outline(start: [0 mm, 0 mm], segments: [cad.line(to: [40 mm, 0 mm]),\n"
                "        cad.bspline(to: [0 mm, 30 mm], poles: [[50 mm, 20 mm], [20 mm, 40 mm]])]);\n"
                "    export const wave_v = cad.volume(cad.extrude(wave, 5 mm));\n"
                "    export const lines_v = cad.volume(cad.extrude(cad.outline(start: [0 mm, 0 mm], segments: [\n"
                "        cad.line(to: [40 mm, 0 mm]), cad.bspline(to: [0 mm, 30 mm], poles: [[40 mm, 30 mm]], degree: 1)]), 5 mm));\n"
                "    export const quarter_v = cad.volume(cad.extrude(cad.outline(start: [10 mm, 0 mm], segments: [\n"
                "        cad.bspline(to: [0 mm, 10 mm], poles: [[10 mm, 10 mm]], degree: 2, weights: [1, 0.7071067811865476, 1]),\n"
                "        cad.line(to: [0 mm, 0 mm])]), 1 mm));\n"
                "    export const knotted_v = cad.volume(cad.extrude(cad.outline(start: [0 mm, 0 mm], segments: [\n"
                "        cad.line(to: [40 mm, 0 mm]), cad.bspline(to: [0 mm, 30 mm], poles: [[50 mm, 10 mm], [45 mm, 30 mm], [20 mm, 40 mm]],\n"
                "        knots: [0, 0, 0, 0, 0.3, 1, 1, 1, 1]), cad.tangent(to: [-10 mm, 10 mm])]), 2 mm));\n"
                '    export const side_v = cad.volume(cad.extrude(cad.on(wave, plane: "yz"), 5 mm));\n')
    BAD_BSPLINES = (
        ("poles: [[50 mm, 20 mm]], degree: 0", "a B-spline's degree must be 1 or more, found 0"),
        ("poles: [[50 mm, 20 mm]]", "a B-spline of degree 3 needs at least 4 poles, its start and to: included; it has 3"),
        ("poles: [[50 mm, 20 mm], [20 mm, 40 mm]], knots: [0, 0, 0, 0, 1, 1, 1]",
         "a B-spline of degree 3 with 4 poles (its start and to: included) takes 8 knots; found 7"),
        ("poles: [[50 mm, 20 mm], [20 mm, 40 mm]], knots: [0, 0, 0, 0.5, 1, 1, 1, 1]",
         "a B-spline's first 4 knots must be equal, and so must its last 4"),
        ("poles: [[50 mm, 20 mm], [45 mm, 30 mm], [20 mm, 40 mm]], knots: [0, 0, 0, 0, 0.6, 0.3, 1, 1, 1]",
         "a B-spline's knots must never decrease"),
        ("poles: [[50 mm, 20 mm], [20 mm, 40 mm]], weights: [1, 1, 1]",
         "a B-spline with 4 poles (its start and to: included) takes 4 weights; found 3"),
        ("poles: [[50 mm, 20 mm], [20 mm, 40 mm]], weights: [1, 0, 1, 1]", "a B-spline's weights must all be more than 0"),
    )

    def test_bsplines_from_poles_and_knots(self):
        v = values(cad(self.BSPLINES.replace("export const side_v", "const side_v")))
        self.assertAlmostEqual(v["parts.lines_v"].n * 1e9, 40 * 30 * 5, places=3)  # degree 1 is the poles' polygon
        self.assertAlmostEqual(v["parts.quarter_v"].n * 1e9, math.pi * 100 / 4, places=4)  # an exact quarter circle
        self.assertAlmostEqual(v["parts.wave_v"].n * 1e6, 5.925, places=3)
        self.assertAlmostEqual(v["parts.knotted_v"].n * 1e6, 3.3064, places=3)

    def test_bad_bsplines_are_cad_invalid(self):
        for args, _why in self.BAD_BSPLINES:
            with self.subTest(args=args):
                src = cad("export const s = cad.extrude(cad.outline(start: [0 mm, 0 mm], segments: [cad.line(to: [40 mm, 0 mm]),"
                          f" cad.bspline(to: [0 mm, 30 mm], {args})]), 5 mm);")
                self.assertEqual(codes(src, evaluate_too=True), ["CAD_INVALID"])

    def test_both_compilers_make_the_same_bsplines(self):
        """cad.bspline draws the same curve through the native CAD worker (Gmsh's B-spline) as through CadQuery, and
        both compilers give the same CAD_INVALID errors; skipped when the native compiler is not built."""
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
        head = "module t {\nexport @cad module parts {\n    import std.cad as cad;\n"
        cases = [("bsplines.dp", head + self.BSPLINES + "}\n}\n", None)]
        for i, (args, why) in enumerate(self.BAD_BSPLINES):
            cases.append((f"bad{i}.dp", head + "    export const s = cad.extrude(cad.outline(start: [0 mm, 0 mm], segments: ["
                          f"cad.line(to: [40 mm, 0 mm]), cad.bspline(to: [0 mm, 30 mm], {args})]), 5 mm);\n}}\n}}\n", why))
        with tempfile.TemporaryDirectory() as tmp:
            for name, text, why in cases:
                f = Path(tmp) / name
                f.write_text(text, encoding="utf-8")
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = cli_main(["eval", "--python", str(f)])
                got = native.evaluate(f)
                with self.subTest(source=name):
                    if why is None:
                        self.assertEqual(code, 0, err.getvalue())
                        self.assertEqual((got.code, got.out), (code, out.getvalue()), got.errors)
                        self.assertIn("parts.quarter_v = 0.0785398 cm^3", got.out)
                    else:
                        self.assertNotEqual(got.code, 0)
                        self.assertIn(why, got.errors)
                        self.assertIn(why, err.getvalue())

    WEDGE = ("    const block = cad.extrude(cad.rect(40 mm, 30 mm), 20 mm);\n"
             "    const tilt = [0, -0.5, 0.8660254037844386];\n"
             "    const cutter = cad.extrude(cad.on(cad.rect(100 mm, 100 mm), origin: [0 mm, 0 mm, 15 mm], x: [1, 0, 0], "
             "normal: tilt), 50 mm);\n"
             "    const wedge = cad.cut(block, cutter);\n"
             "    const down = [0, 0.5, -0.8660254037844386];\n")
    ALONG = ("    export const wedge_v = cad.volume(wedge);\n"
             '    export const drilled_v = cad.volume(cad.hole(wedge, x: 5 mm, y: 0 mm, z: 15 mm, along: down, diameter: 4 mm, name: "vent"));\n'
             "    export const sunk_v = cad.volume(cad.hole(wedge, x: -8 mm, y: 0 mm, z: 15 mm, along: down, diameter: 4 mm, "
             'countersink: 8 mm, name: "sunk"));\n'
             "    export const blind_v = cad.volume(cad.hole(wedge, x: 8 mm, y: 0 mm, z: 15 mm, along: down, diameter: 4 mm, "
             'depth: 6 mm, counterbore: 7 mm, counterbore_depth: 2 mm, name: "blind"));\n')
    BAD_ALONG = (
        ("x: 5 mm, y: 0 mm, along: down", "hole 'h': z: and along: go together"),
        ("x: 5 mm, y: 0 mm, z: 15 mm, along: [0, 0, 0]", "hole 'h': along: is [0, 0, 0], which has no direction"),
        ('x: 5 mm, y: 0 mm, z: 15 mm, along: down, face: "+z"', "hole 'h' takes face: or along:, not both"),
        ("x: 5 mm, y: 0 mm, z: 10 mm, along: down", "hole 'h' starts at (5, 0, 10) mm, but the part reaches"),
        ("x: 5 mm, y: 0 mm, z: 30 mm, along: down", "mm off the part"),
    )

    def test_a_hole_drilled_along_a_direction(self):
        v = values(cad(self.WEDGE + self.ALONG))
        hole = math.pi * 4 * 15 / math.cos(math.radians(30))  # from the slope at y = 0 to the bottom
        self.assertAlmostEqual((v["parts.wedge_v"].n - v["parts.drilled_v"].n) * 1e9, hole, delta=1.0)
        self.assertLess(v["parts.sunk_v"].n, v["parts.drilled_v"].n)
        self.assertLess(v["parts.drilled_v"].n, v["parts.blind_v"].n)
        self.assertLess(v["parts.blind_v"].n, v["parts.wedge_v"].n)

    def test_bad_holes_along_a_direction_are_errors(self):
        for args, _why in self.BAD_ALONG:
            with self.subTest(args=args):
                src = cad(self.WEDGE + f'export const h = cad.hole(wedge, {args}, diameter: 4 mm, name: "h");')
                self.assertEqual(len(codes(src, evaluate_too=True)), 1)

    def test_both_compilers_drill_the_same_holes_along_a_direction(self):
        """cad.hole with z: and along: drills the same hole in both compilers, with the same errors; skipped when the
        native compiler is not built."""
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
        head = "module t {\nexport @cad module parts {\n    import std.cad as cad;\n" + self.WEDGE
        cases = [("along.dp", head + self.ALONG + "}\n}\n", None)]
        for i, (args, why) in enumerate(self.BAD_ALONG):
            cases.append((f"bad{i}.dp", head + f'    export const h = cad.hole(wedge, {args}, diameter: 4 mm, name: "h");\n}}\n}}\n', why))
        with tempfile.TemporaryDirectory() as tmp:
            for name, text, why in cases:
                f = Path(tmp) / name
                f.write_text(text, encoding="utf-8")
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = cli_main(["eval", "--python", str(f)])
                got = native.evaluate(f)
                with self.subTest(source=name):
                    if why is None:
                        self.assertEqual(code, 0, err.getvalue())
                        self.assertEqual((got.code, got.out), (code, out.getvalue()), got.errors)
                    else:
                        self.assertNotEqual(got.code, 0)
                        self.assertIn(why, got.errors)
                        self.assertIn(why, err.getvalue())

    TILT = "[0, -0.5, 0.8660254037844386]"  # the xy plane's normal tilted 30 deg about x

    def test_a_sketch_on_a_plane_given_by_its_frame(self):
        """cad.on(origin:, x:, normal:) puts a sketch on any plane: its x along x, its y along normal x x."""
        on = "cad.on(cad.rect(20 mm, 10 mm), origin: [0 mm, 0 mm, 0 mm], x: [1, 0, 0], normal: " + self.TILT + ")"
        v = values(cad(f"const tilt = {on};\n"
                       "export const a = cad.volume(cad.extrude(tilt, 10 mm));\n"
                       "export const b = cad.bounds(cad.extrude(tilt, 10 mm));\n"
                       "export const sym = cad.bounds(cad.extrude(tilt, 10 mm, symmetric: true));\n"
                       "export const drafted = cad.volume(cad.extrude(tilt, 10 mm, draft: 5 deg));\n"
                       "export const flat = cad.volume(cad.extrude(cad.rect(20 mm, 10 mm), 10 mm, draft: 5 deg));"))
        self.assertAlmostEqual(v["parts.a"].n * 1e9, 2000, places=6)
        c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
        # corners (+-10, +-5 cos, +-5 sin) pushed 10 mm along (0, -sin, cos)
        want = [[-10, -5 * c - 10 * s, -5 * s], [10, 5 * c, 5 * s + 10 * c]]
        got = [[q.n * 1000 for q in row] for row in v["parts.b"]]
        for row, w in zip(got, want):
            for g, x in zip(row, w):
                self.assertAlmostEqual(g, x, places=4)
        sym = [[q.n * 1000 for q in row] for row in v["parts.sym"]]
        self.assertAlmostEqual(sym[1][2], 5 * s + 5 * c, places=4)
        self.assertAlmostEqual(v["parts.drafted"].n, v["parts.flat"].n, places=15)  # the same prism, turned

    def test_a_frame_like_a_main_plane_makes_the_same_solid(self):
        v = values(cad("const s = cad.circle(6 mm);\n"
                       "const a = cad.extrude(cad.on(s, origin: [0 mm, 0 mm, 5 mm], x: [1, 0, 0], normal: [0, 0, 1]), "
                       "10 mm);\n"
                       'const b = cad.extrude(cad.on(s, plane: "xy", at: 5 mm), 10 mm);\n'
                       "const c = cad.extrude(cad.on(s, origin: [0 mm, 7 mm, 0 mm], x: [2, 0, 0], normal: [0, -3, 0]), "
                       "10 mm);\n"
                       'const d = cad.extrude(cad.on(s, plane: "xz", at: 7 mm), 10 mm);\n'
                       "export const va = cad.volume(a);\nexport const vb = cad.volume(b);\n"
                       "export const ba = cad.bounds(a);\nexport const bb = cad.bounds(b);\n"
                       "export const bc = cad.bounds(c);\nexport const bd = cad.bounds(d);\n"
                       "export const both = cad.volume(cad.intersect(a, b));"))
        self.assertAlmostEqual(v["parts.va"].n, v["parts.vb"].n, places=15)
        self.assertAlmostEqual(v["parts.both"].n, v["parts.va"].n, places=15)
        for one, other in (("ba", "bb"), ("bc", "bd")):
            for r1, r2 in zip(v["parts." + one], v["parts." + other]):
                for q1, q2 in zip(r1, r2):
                    self.assertAlmostEqual(q1.n, q2.n, places=9)

    def test_a_revolve_and_a_loft_on_planes_given_by_frames(self):
        """A revolve turns about the sketch's own y through its origin; a loft goes through tilted sketches."""
        v = values(cad("const r = cad.on(cad.rect(10 mm, 10 mm, x: 15 mm), origin: [0 mm, 0 mm, 0 mm], x: [1, 0, 0], "
                       "normal: " + self.TILT + ");\n"
                       "export const quarter = cad.volume(cad.revolve(r, angle: 90 deg));\n"
                       "export const whole = cad.volume(cad.revolve(r));\n"
                       "export const up = cad.bounds(cad.revolve(r));\n"
                       "export const l = cad.volume(cad.loft([cad.on(cad.circle(5 mm), origin: [0 mm, 0 mm, 0 mm], "
                       "x: [1, 0, 0], normal: " + self.TILT + "), cad.on(cad.circle(5 mm), origin: [0 mm, 0 mm, 20 mm], "
                       "x: [1, 0, 0], normal: [0, 0, 1])]));"))
        self.assertAlmostEqual(v["parts.quarter"].n * 1e9, math.pi / 2 * 100 * 15, places=4)
        self.assertAlmostEqual(v["parts.whole"].n * 1e9, 2 * math.pi * 100 * 15, places=4)
        # the axis is the sketch's y, (0, cos 30, sin 30): the ring's top reaches 5 sin 30 + 20 cos 30 up
        c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
        self.assertAlmostEqual(v["parts.up"][1][2].n * 1000, 5 * s + 20 * c, places=3)
        self.assertGreater(v["parts.l"].n, 0)

    def test_a_plane_given_by_its_frame_is_checked(self):
        s = "cad.rect(20 mm, 10 mm)"
        cases = {
            "not both": f'cad.on({s}, plane: "xy", origin: [0 mm, 0 mm, 0 mm], x: [1, 0, 0], normal: [0, 0, 1])',
            "(missing origin:, x:, normal:)": f"cad.on({s})",
            "(missing normal:)": f"cad.on({s}, origin: [0 mm, 0 mm, 0 mm], x: [1, 0, 0])",
            "at: goes with plane:": f"cad.on({s}, origin: [0 mm, 0 mm, 0 mm], x: [1, 0, 0], normal: [0, 0, 1], at: 2 mm)",
            "x: is [0, 0, 0]": f"cad.on({s}, origin: [0 mm, 0 mm, 0 mm], x: [0, 0, 0], normal: [0, 0, 1])",
            "normal: is [0, 0, 0]": f"cad.on({s}, origin: [0 mm, 0 mm, 0 mm], x: [1, 0, 0], normal: [0, 0, 0])",
            "square to its normal:": f"cad.on({s}, origin: [0 mm, 0 mm, 0 mm], x: [1, 0, 0.001], normal: [0, 0, 1])",
        }
        for said, on in cases.items():
            with self.subTest(said=said):
                r = check_text(cad(f"export const v = cad.volume(cad.extrude({on}, 5 mm));"))
                self.assertTrue(r.ok, [d.render() for d in r.diags])
                evaluate(r)
                self.assertEqual(r.diags.codes(), ["CAD_INVALID"])
                self.assertIn(said, "\n".join(d.render() for d in r.diags))
        r = check_text(cad(f"export const v = cad.on({s}, origin: [0 mm, 0 mm], x: [1, 0, 0], normal: [0, 0, 1]);"))
        self.assertEqual(r.diags.codes(), ["TYPE_MISMATCH"])

    def test_both_compilers_place_sketches_on_frames_alike(self):
        """The native compiler puts sketches on planes given by their frames as Python does: a tilted extrude, a
        drafted one, a revolve and a loft; skipped when the native compiler is not built."""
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
        tilt = "origin: [0 mm, 0 mm, 0 mm], x: [1, 0, 0], normal: " + self.TILT
        src = ("module t {\nexport @cad module parts {\n    import std.cad as cad;\n"
               f"    const tilt = cad.on(cad.rect(20 mm, 10 mm), {tilt});\n"
               "    export const a = cad.volume(cad.extrude(tilt, 10 mm));\n"
               "    export const b = cad.bounds(cad.extrude(tilt, 10 mm));\n"
               "    export const sym = cad.bounds(cad.extrude(tilt, 10 mm, symmetric: true));\n"
               "    export const drafted = cad.volume(cad.extrude(tilt, 10 mm, draft: 5 deg));\n"
               "    export const db = cad.bounds(cad.extrude(tilt, 10 mm, draft: 5 deg));\n"
               f"    const r = cad.on(cad.rect(10 mm, 10 mm, x: 15 mm), {tilt});\n"
               "    export const quarter = cad.volume(cad.revolve(r, angle: 90 deg));\n"
               "    export const qb = cad.bounds(cad.revolve(r, angle: 90 deg));\n"
               "    export const same = cad.bounds(cad.extrude(cad.on(cad.circle(6 mm), origin: [0 mm, 0 mm, 5 mm], "
               "x: [1, 0, 0], normal: [0, 0, 1]), 10 mm));\n"
               f"    export const l = cad.volume(cad.loft([cad.on(cad.circle(5 mm), {tilt}), "
               "cad.on(cad.circle(5 mm), origin: [0 mm, 0 mm, 20 mm], x: [1, 0, 0], normal: [0, 0, 1])]));\n}\n}\n")
        bad = ("module t {\nexport @cad module parts {\n    import std.cad as cad;\n"
               "    export const c = cad.on(cad.rect(20 mm, 10 mm), origin: [0 mm, 0 mm, 0 mm], x: [1, 0, 1], "
               "normal: [0, 0, 1]);\n}\n}\n")
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in (("frames.dp", src), ("skew.dp", bad)):
                f = Path(tmp) / name
                f.write_text(text, encoding="utf-8")
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = cli_main(["eval", "--python", str(f)])
                got = native.evaluate(f)
                with self.subTest(source=name):
                    if name == "frames.dp":
                        self.assertEqual(code, 0, err.getvalue())
                        self.assertEqual((got.code, got.out), (code, out.getvalue()), got.errors)
                        self.assertIn("parts.a       = 2 cm^3", got.out)
                    else:
                        self.assertNotEqual(got.code, 0)
                        self.assertIn("cad.on's x: must lie in the plane, square to its normal:", got.errors)
                        self.assertIn("cad.on's x: must lie in the plane, square to its normal:", err.getvalue())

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



# a paperclip's centre line: straight runs joined by half turns of radius 10 mm and 7 mm, all tangent
CLIP = ("const clip = cad.on(cad.path(start: [0 mm, 0 mm], segments: [\n"
        "    cad.line(to: [40 mm, 0 mm]),\n"
        "    cad.arc(to: [40 mm, 20 mm], through: [50 mm, 10 mm]),\n"
        "    cad.line(to: [5 mm, 20 mm]),\n"
        "    cad.arc(to: [5 mm, 6 mm], through: [-2 mm, 13 mm]),\n"
        "    cad.line(to: [35 mm, 6 mm])]), plane: \"xy\");\n")
CLIP_LENGTH = 40 + math.pi * 10 + 35 + math.pi * 7 + 30  # mm


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class PathSweeps(unittest.TestCase):
    """cad.sweep(profile, along: cad.path(...)): a profile swept along a sketched path of lines, arcs and splines, as
    Onshape and SolidWorks sweep, the profile left where it is drawn."""

    def test_a_paperclip(self):
        v = values(cad(CLIP + "const wire = cad.sweep(cad.on(cad.circle(2 mm), plane: \"yz\"), along: clip);\n"
                              "export const vol = cad.volume(wire);\nexport const box = cad.bounds(wire);"))
        # Pappus: a circle swept along a planar path whose bends are wider than it is gives its area times the length
        self.assertAlmostEqual(v["parts.vol"].n * 1e9 / (math.pi * 4 * CLIP_LENGTH), 1.0, places=5)
        lo, hi = ([c.n * 1000 for c in corner] for corner in v["parts.box"])
        for got, want in zip(lo + hi, [-4, -2, -2, 52, 22, 2]):
            self.assertAlmostEqual(got, want, places=3)

    def test_the_profile_stays_where_it_is_drawn(self):
        # the circle 3 mm above the path's start: the wire runs 3 mm above the path all the way
        v = values(cad(CLIP + "export const box = cad.bounds(cad.sweep(cad.on(cad.circle(2 mm, y: 3 mm), "
                              "plane: \"yz\"), along: clip));"))
        lo, hi = ([c.n * 1000 for c in corner] for corner in v["parts.box"])
        self.assertAlmostEqual(lo[2], 1.0, places=3)
        self.assertAlmostEqual(hi[2], 5.0, places=3)

    def test_a_spline_and_a_tangent_arc_on_another_plane(self):
        v = values(cad("const bent = cad.on(cad.path(start: [0 mm, 0 mm], segments: [cad.line(to: [0 mm, 30 mm]), "
                       "cad.tangent(to: [20 mm, 50 mm]), cad.spline(to: [60 mm, 40 mm], through: [[40 mm, 55 mm]])]), "
                       "plane: \"xz\");\n"
                       "export const s = cad.volume(cad.sweep(cad.rect(6 mm, 4 mm), along: bent));"))
        self.assertGreater(v["parts.s"].n * 1e9, 24 * (30 + 10 * math.pi + 40))

    def test_a_sharp_corner_is_mitred(self):
        # a 6 x 4 mm bar bent square: mitred, it holds its section times the centre line's length
        v = values(cad("const corner = cad.on(cad.path(start: [0 mm, 0 mm], segments: [cad.line(to: [0 mm, 30 mm]), "
                       "cad.line(to: [30 mm, 30 mm])]), plane: \"xz\");\n"
                       "export const s = cad.volume(cad.sweep(cad.rect(6 mm, 4 mm), along: corner));"))
        self.assertAlmostEqual(v["parts.s"].n * 1e9, 24 * 60, places=3)

    def test_a_path_is_open(self):
        path = "cad.path(start: [0 mm, 0 mm], segments: [cad.line(to: [10 mm, 0 mm]), cad.line(to: [10 mm, 10 mm])])"
        for body in (f"export const p = cad.extrude({path}, 5 mm);",
                     f"export const p = cad.sweep({path}, along: {path});",
                     "export const p = cad.sweep(cad.circle(1 mm), along: cad.rect(10 mm, 10 mm));",
                     "export const p = cad.sweep(cad.circle(1 mm));",
                     f"export const p = cad.sweep(cad.circle(1 mm), along: {path}, path: [[0 mm, 0 mm, 0 mm], "
                     "[1 mm, 0 mm, 0 mm]]);",
                     "export const p = cad.path(start: [0 mm, 0 mm], segments: [cad.tangent(to: [1 mm, 1 mm])]);"):
            with self.subTest(body=body):
                self.assertEqual(codes(cad(body), evaluate_too=True), ["CAD_INVALID"])

    def test_both_compilers_sweep_the_same_paperclip(self):
        """The native compiler sweeps along a path as Python does (Open CASCADE's pipe shell, corrected Frenet, in
        runtime/vy_occt.h); skipped when the native compiler is not built."""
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
        src = ("module t {\nexport @cad module parts {\n    import std.cad as cad;\n    " + CLIP.replace("\n", "\n    ")
               + "export const wire = cad.sweep(cad.on(cad.circle(2 mm), plane: \"yz\"), along: clip);\n"
               "    export const vol = cad.volume(wire);\n"
               "    export const raised = cad.bounds(cad.sweep(cad.on(cad.circle(2 mm, y: 3 mm), plane: \"yz\"), along: clip));\n"
               "    const bent = cad.on(cad.path(start: [0 mm, 0 mm], segments: [cad.line(to: [0 mm, 30 mm]), "
               "cad.tangent(to: [20 mm, 50 mm]), cad.spline(to: [60 mm, 40 mm], through: [[40 mm, 55 mm]])]), plane: \"xz\");\n"
               "    export const pipe = cad.volume(cad.sweep(cad.rect(6 mm, 4 mm), along: bent));\n"
               "    const corner = cad.on(cad.path(start: [0 mm, 0 mm], segments: [cad.line(to: [0 mm, 30 mm]), "
               "cad.line(to: [30 mm, 30 mm])]), plane: \"xz\");\n"
               "    export const bar = cad.volume(cad.sweep(cad.rect(6 mm, 4 mm), along: corner));\n}\n}\n")
        bad = ("module t {\nexport @cad module parts {\n    import std.cad as cad;\n"
               "    export const p = cad.extrude(cad.path(start: [0 mm, 0 mm], segments: [cad.line(to: [10 mm, 0 mm]), "
               "cad.line(to: [10 mm, 10 mm])]), 5 mm);\n}\n}\n")
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in (("clip.dp", src), ("open.dp", bad)):
                f = Path(tmp) / name
                f.write_text(text, encoding="utf-8")
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = cli_main(["eval", "--python", str(f)])
                got = native.evaluate(f)
                with self.subTest(source=name):
                    if name == "clip.dp":
                        self.assertEqual((got.code, got.out), (code, out.getvalue()), got.errors)
                        self.assertIn("parts.vol    = 1.9906 cm^3", got.out)
                        self.assertIn("parts.bar    = 1.44 cm^3", got.out)
                    else:
                        self.assertNotEqual(got.code, 0)
                        self.assertIn("cad.extrude needs a closed sketch, or a cad.path with left: or right: (a wall)", got.errors)
                        self.assertIn("cad.extrude needs a closed sketch, or a cad.path with left: or right: (a wall)", err.getvalue())


# a 30 mm line up z for the scaled and thin sweeps, and the circle-to-octagon loft Onshape's loft3 shells
RISE = "const rise = cad.on(cad.path(start: [0 mm, 0 mm], segments: [cad.line(to: [0 mm, 30 mm])]), plane: \"xz\");\n"
OCTAGON_CUP = ("const round = cad.outline(start: [-23.096988 mm, -9.567086 mm], segments: [\n"
               "    cad.arc(to: [-9.567086 mm, -23.096988 mm], through: [-17.67767 mm, -17.67767 mm]),\n"
               "    cad.arc(to: [9.567086 mm, -23.096988 mm], through: [0 mm, -25 mm]),\n"
               "    cad.arc(to: [23.096988 mm, -9.567086 mm], through: [17.67767 mm, -17.67767 mm]),\n"
               "    cad.arc(to: [23.096988 mm, 9.567086 mm], through: [25 mm, 0 mm]),\n"
               "    cad.arc(to: [9.567086 mm, 23.096988 mm], through: [17.67767 mm, 17.67767 mm]),\n"
               "    cad.arc(to: [-9.567086 mm, 23.096988 mm], through: [0 mm, 25 mm]),\n"
               "    cad.arc(to: [-23.096988 mm, 9.567086 mm], through: [-17.67767 mm, 17.67767 mm]),\n"
               "    cad.arc(to: [-23.096988 mm, -9.567086 mm], through: [-25 mm, 0 mm])]);\n"
               "const octagon = cad.outline(start: [-20.710678 mm, -50 mm], segments: [\n"
               "    cad.line(to: [20.710678 mm, -50 mm]), cad.line(to: [50 mm, -20.710678 mm]),\n"
               "    cad.line(to: [50 mm, 20.710678 mm]), cad.line(to: [20.710678 mm, 50 mm]),\n"
               "    cad.line(to: [-20.710678 mm, 50 mm]), cad.line(to: [-50 mm, 20.710678 mm]),\n"
               "    cad.line(to: [-50 mm, -20.710678 mm]), cad.line(to: [-20.710678 mm, -50 mm])]);\n"
               "const cup = cad.shell(cad.loft([cad.on(round, plane: \"xy\"), cad.on(octagon, plane: \"xy\", at: 100 mm)]), "
               "thickness: 2.5 mm, open: \"+z\");\n")


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class ScaledAndThinSweeps(unittest.TestCase):
    """cad.sweep(profile, along: path, scale:, inside:, outside:): the profile grown or shrunk along the path, and
    a thin sweep, a wall each side of the swept outline, as Onshape sweeps them."""

    def volume(self, sweep: str) -> float:
        return values(cad(RISE + f"export const vol = cad.volume({sweep});"))["parts.vol"].n * 1e9

    def test_a_scaled_circle_along_a_line_is_a_cone(self):
        vol = self.volume("cad.sweep(cad.on(cad.circle(5 mm), plane: \"xy\"), along: rise, scale: 0.5)")
        self.assertAlmostEqual(vol, math.pi * 30 / 3 * (25 + 12.5 + 6.25), places=3)

    def test_a_thin_sweep_is_a_tube(self):
        vol = self.volume("cad.sweep(cad.on(cad.circle(5 mm), plane: \"xy\"), along: rise, inside: 1 mm, outside: 1 mm)")
        self.assertAlmostEqual(vol, math.pi * (36 - 16) * 30, places=3)
        vol = self.volume("cad.sweep(cad.on(cad.circle(5 mm), plane: \"xy\"), along: rise, outside: 2 mm)")
        self.assertAlmostEqual(vol, math.pi * (49 - 25) * 30, places=3)

    def test_wrong_scales_and_walls_are_refused(self):
        two = ("cad.on(cad.path(start: [0 mm, 0 mm], segments: [cad.line(to: [0 mm, 30 mm]), "
               "cad.line(to: [10 mm, 30 mm])]), plane: \"xz\")")
        for sweep in ("cad.sweep(cad.circle(5 mm), along: rise, scale: 0)",
                      "cad.sweep(cad.circle(5 mm), along: rise, inside: -1 mm)",
                      "cad.sweep(cad.circle(5 mm), along: rise, inside: 0 mm, outside: 0 mm)",
                      f"cad.sweep(cad.circle(5 mm), along: {two}, scale: 0.5)",
                      "cad.sweep(cad.circle(5 mm), path: [[0 mm, 0 mm, 0 mm], [0 mm, 0 mm, 9 mm]], scale: 0.5)"):
            with self.subTest(sweep=sweep):
                self.assertEqual(codes(cad(RISE + f"export const p = {sweep};"), evaluate_too=True), ["CAD_INVALID"])

    def test_a_shell_open_wide_offsets_face_by_face(self):
        """Open CASCADE can offset neither the cup's walls nor the cup whole; cad.shell then offsets each face on
        its own (cad_shapes.hollow_by_faces)."""
        v = values(cad(OCTAGON_CUP + "export const vol = cad.volume(cup);"))
        self.assertAlmostEqual(v["parts.vol"].n * 1e9, 64756.96, delta=0.05)

    def test_both_compilers_make_the_same_scaled_and_thin_sweeps(self):
        """The native compiler sweeps, thins and shells as Python does (runtime/vy_occt.h); skipped when the
        native compiler is not built."""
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
        body = (RISE + OCTAGON_CUP
                + "export const cone = cad.volume(cad.sweep(cad.on(cad.circle(5 mm), plane: \"xy\"), along: rise, scale: 0.5));\n"
                "export const tube = cad.volume(cad.sweep(cad.on(cad.circle(5 mm), plane: \"xy\"), along: rise, inside: 1 mm, outside: 1 mm));\n"
                "export const taper = cad.volume(cad.sweep(cad.on(cad.circle(5 mm), plane: \"xy\"), along: rise, scale: 0.7, inside: 1 mm, outside: 1 mm));\n"
                "export const vol = cad.volume(cup);\n")
        src = "module t {\nexport @cad module parts {\n    import std.cad as cad;\n    " + body.replace("\n", "\n    ") + "\n}\n}\n"
        bad = {"zero.dp": ("cad.sweep(cad.circle(5 mm), along: rise, scale: 0)", "a sweep's scale: is more than 0, not 0"),
               "walls.dp": ("cad.sweep(cad.circle(5 mm), along: rise, inside: -1 mm)",
                            "a thin sweep's inside: and outside: are not negative, and one of them is more than 0"),
               "points.dp": ("cad.sweep(cad.circle(5 mm), path: [[0 mm, 0 mm, 0 mm], [0 mm, 0 mm, 9 mm]], scale: 0.5)",
                             "scale:, inside: and outside: go with a sweep along: a cad.path")}
        with tempfile.TemporaryDirectory() as tmp:
            files = {"sweeps.dp": src}
            for name, (sweep, _) in bad.items():
                files[name] = ("module t {\nexport @cad module parts {\n    import std.cad as cad;\n    " + RISE
                               + f"    export const p = {sweep};\n}}\n}}\n")
            for name, text in files.items():
                f = Path(tmp) / name
                f.write_text(text, encoding="utf-8")
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = cli_main(["eval", "--python", str(f)])
                got = native.evaluate(f)
                with self.subTest(source=name):
                    if name == "sweeps.dp":
                        self.assertEqual((got.code, got.out), (code, out.getvalue()), got.errors)
                        self.assertIn("parts.tube", got.out)
                    else:
                        self.assertNotEqual(got.code, 0)
                        self.assertIn(bad[name][1], got.errors)
                        self.assertIn(bad[name][1], err.getvalue())


FENCE = ("const fence_line = cad.on(cad.path(start: [0 mm, 0 mm], segments: [cad.line(to: [40 mm, 0 mm]), "
         "cad.line(to: [40 mm, 25 mm])]), plane: \"xy\");\n")


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class PathWalls(unittest.TestCase):
    """cad.extrude(path, height:, left:, right:): a wall of even thickness along an open path, as Onshape's thin
    extrude and its thicken of an extruded surface make one."""

    def box_and_volume(self, wall):
        v = values(cad(FENCE + f"const w = {wall};\nexport const vol = cad.volume(w);\nexport const box = cad.bounds(w);"))
        lo, hi = ([c.n * 1000 for c in corner] for corner in v["parts.box"])
        return v["parts.vol"].n * 1e9, lo + hi

    def test_a_wall_on_the_left_of_the_path(self):
        # facing along the path from above, +y is on the left of the first line and -x of the second
        vol, box = self.box_and_volume("cad.extrude(fence_line, height: 15 mm, left: 2 mm)")
        self.assertAlmostEqual(vol, (40 * 2 + 2 * 23) * 15, places=3)
        for got, want in zip(box, [0, 0, 0, 40, 25, 15]):
            self.assertAlmostEqual(got, want, places=4)

    def test_a_wall_on_the_right_and_one_on_both_sides(self):
        vol, box = self.box_and_volume("cad.extrude(fence_line, height: 15 mm, right: 2 mm)")
        self.assertAlmostEqual(vol, (42 * 2 + 2 * 25) * 15, places=3)
        for got, want in zip(box, [0, -2, 0, 42, 25, 15]):
            self.assertAlmostEqual(got, want, places=4)
        vol, box = self.box_and_volume("cad.extrude(fence_line, height: 10 mm, left: 1 mm, right: 3 mm)")
        self.assertAlmostEqual(vol, (43 * 4 + 4 * 24) * 10, places=3)
        for got, want in zip(box, [0, -3, 0, 43, 25, 10]):
            self.assertAlmostEqual(got, want, places=4)

    def test_what_a_wall_takes(self):
        for body in ("export const p = cad.extrude(fence_line, height: 5 mm);",
                     "export const p = cad.extrude(cad.rect(10 mm, 10 mm), height: 5 mm, left: 1 mm);",
                     "export const p = cad.extrude(fence_line, height: 5 mm, left: 1 mm, symmetric: true);",
                     "export const p = cad.extrude(fence_line, height: 5 mm, left: 1 mm, draft: 2 deg);",
                     "export const p = cad.extrude(fence_line, height: 5 mm, left: -1 mm);",
                     "export const p = cad.extrude(fence_line, height: 5 mm, left: 0 mm, right: 0 mm);"):
            with self.subTest(body=body):
                self.assertEqual(codes(cad(FENCE + body), evaluate_too=True), ["CAD_INVALID"])

    def test_both_compilers_make_the_same_walls(self):
        """The native compiler makes a wall as Python does (Open CASCADE's prism and offsets, in runtime/vy_occt.h);
        skipped when the native compiler is not built."""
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
        src = ("module t {\nexport @cad module parts {\n    import std.cad as cad;\n    " + FENCE
               + "    export const left = cad.volume(cad.extrude(fence_line, height: 15 mm, left: 2 mm));\n"
               "    export const right = cad.bounds(cad.extrude(fence_line, height: 15 mm, right: 2 mm));\n"
               "    const bent = cad.on(cad.path(start: [0 mm, 0 mm], segments: [cad.arc(to: [20 mm, 0 mm], through: [10 mm, 10 mm]), "
               "cad.line(to: [30 mm, -5 mm])]), plane: \"yz\");\n"
               "    export const bent_box = cad.bounds(cad.extrude(bent, height: 6 mm, left: 1.5 mm));\n}\n}\n")
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "walls.dp"
            f.write_text(src, encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli_main(["eval", "--python", str(f)])
            got = native.evaluate(f)
            self.assertEqual((got.code, got.out), (code, out.getvalue()), got.errors)
            self.assertIn("parts.left", got.out)


if __name__ == "__main__":
    unittest.main()
