"""How an assembly moves (asm.joint, asm.posable) and how a material looks (colour, finish)."""

import math
import unittest

from helpers import check_text, evaluate

try:
    import cadquery  # noqa: F401

    HAVE_CQ = True
except ImportError:
    HAVE_CQ = False

HEAD = '''module t { export @cad module c {
    import std.cad as cad;
    import std.assembly as asm;
    import std.material as mat;
    const navy = mat.material(name: "painted navy", density: 1050 [kg/m^3], colour: "#08225a", finish: "gloss");
    const bar = mat.assign(cad.translate(cad.box(size: [40 mm, 10 mm, 10 mm]), x: 20 mm), navy);
    const parts = asm.assembly([asm.place(bar, id: "a"), asm.place(bar, id: "b", at: [45 mm, 0 mm, 0 mm])]);
'''


def run(body):
    r = check_text(HEAD + body + "\n} }")
    if not r.ok:
        return None, r.diags.codes(), r
    ev = evaluate(r)
    return ({s.qualified.split(".")[-1]: v for s, v in ev.values} if ev.ok else None), r.diags.codes(), r


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class Joints(unittest.TestCase):
    def test_a_chain(self):
        v, codes, _ = run('''
    export const arm = asm.posable(parts, joints: [
        asm.joint(name: "base", at: [0 mm, 0 mm, 0 mm], axis: [0, 0, 2], parts: ["a"], range: [-90 deg, 90 deg]),
        asm.joint(name: "elbow", at: [45 mm, 0 mm, 0 mm], axis: [0, 1, 0], parts: ["b"], parent: "base",
                  slider: "bend", ratio: 0.5)]);''')
        self.assertEqual(codes, [])
        js = v["arm"].joints
        self.assertEqual([j.name for j in js], ["base", "elbow"])
        self.assertEqual(js[0].axis, (0.0, 0.0, 1.0))  # normalised
        self.assertAlmostEqual(js[0].hi, math.pi / 2)
        self.assertEqual((js[1].parent, js[1].slider, js[1].ratio), ("base", "bend", 0.5))

        from daponte import viewer

        parts = [{"name": "a"}, {"name": "b"}]
        page = viewer.joints_of(v["arm"], parts)
        self.assertEqual(page[1]["parent"], 0)
        self.assertEqual(page[1]["parts"], [1])

    def test_refused(self):
        for body, words in (
                ('asm.joint(name: "j", at: [0 mm, 0 mm, 0 mm], axis: [0, 0, 1], parts: ["nobody"])', "not an instance"),
                ('asm.joint(name: "j", at: [0 mm, 0 mm, 0 mm], axis: [0, 0, 1], parts: ["a"], parent: "later")',
                 "not a joint before it"),
                ('asm.joint(name: "j", at: [0 mm, 0 mm, 0 mm], axis: [0, 0, 0], parts: ["a"])', "no direction")):
            _, codes, r = run(f"    export const arm = asm.posable(parts, joints: [{body}]);")
            self.assertIn("CAD_INVALID", codes, body)
            self.assertIn(words, " ".join(d.message for d in r.diags.items), body)
        _, codes, r = run('''    export const arm = asm.posable(parts, joints: [
        asm.joint(name: "j", at: [0 mm, 0 mm, 0 mm], axis: [0, 0, 1], parts: ["a"]),
        asm.joint(name: "k", at: [0 mm, 0 mm, 0 mm], axis: [0, 0, 1], parts: ["a"], parent: "j")]);''')
        self.assertIn("on two joints", " ".join(d.message for d in r.diags.items))

    def test_checked_before_running(self):
        r = check_text(HEAD + '    export const j = asm.joint(name: "j", at: [0 mm, 0 mm, 0 mm], axis: [0 mm, 1 mm], '
                              'parts: ["a"]);\n} }')
        self.assertIn("TYPE_MISMATCH", r.diags.codes())


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class Colour(unittest.TestCase):
    def test_a_materials_own_colour(self):
        v, codes, _ = run("    export const m = navy;")
        self.assertEqual(codes, [])
        from daponte import viewer

        colour, metal, rough, kind = viewer.look_of(v["m"])
        self.assertEqual(colour, "#08225A")
        self.assertEqual(kind, "gloss")
        self.assertLess(rough, 0.3)

    def test_in_the_step_file(self):
        import tempfile
        from pathlib import Path

        from daponte import std_assembly

        v, _, _ = run("    export const p = parts;")
        with tempfile.TemporaryDirectory() as tmp:
            std_assembly.export(v["p"], Path(tmp) / "p", ("step",))
            text = (Path(tmp) / "p.step").read_text(encoding="utf-8", errors="replace")
        # 0x08/255, 0x22/255, 0x5A/255
        self.assertIn("COLOUR_RGB", text)
        import re

        rgb = [tuple(float(x) for x in m) for m in re.findall(r"COLOUR_RGB\('[^']*',([^,]+),([^,]+),([^)]+)\)", text)]
        self.assertTrue(any(all(abs(a - b) < 1e-6 for a, b in zip(c, (8 / 255, 34 / 255, 90 / 255))) for c in rgb), rgb)

    def test_bad_colours(self):
        _, codes, r = run('    const m = mat.material(name: "x", density: 1 [kg/m^3], colour: "navy");\n'
                          '    export const b = mat.assign(cad.box(size: [1 mm, 1 mm, 1 mm]), m);')
        self.assertIn("CAD_INVALID", codes)
        self.assertIn("#RRGGBB", " ".join(d.message for d in r.diags.items))


if __name__ == "__main__":
    unittest.main()
