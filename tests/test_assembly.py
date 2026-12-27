"""std.assembly (roadmap item 37; spec 7.2, 9.2): instances with their own identity, placement,
mounting on features, interference checks, and STEP output. Skipped without CadQuery."""

import tempfile
import unittest
from pathlib import Path

from helpers import check_text, evaluate, values, wrap

from daponte import std_cad
from daponte.cli import main

PARTS = """import std.cad as cad;
import std.assembly as asm;
const plate = cad.extrude(cad.rect(120 mm, 40 mm), 8 mm);
export const base = cad.hole(cad.hole(plate, x: -40 mm, y: 0 mm, diameter: 8 mm, name: "left"),
                             x: 40 mm, y: 0 mm, diameter: 8 mm, name: "right");
export const pin = cad.extrude(cad.circle(4 mm), 20 mm);
export const b = asm.place(base, id: "base");
"""


def cad(body: str) -> str:
    return wrap("export @cad module parts {\n" + PARTS + body + "\n}")


def codes(src: str) -> list[str]:
    r = check_text(src)
    if r.ok:
        evaluate(r)
    return r.diags.codes()


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Assembly(unittest.TestCase):
    def test_identical_parts_are_separate_instances(self):
        v = values(cad("export const p1 = asm.place(pin, id: \"pin_left\", at: b.features.left);\n"
                       "export const p2 = asm.place(pin, id: \"pin_right\", at: b.features.right);\n"
                       "export const rig = asm.assembly([b, p1, p2]);\nexport const ok = asm.clear(rig);"))
        rig = v["parts.rig"]
        self.assertEqual([i.id for i in rig.instances], ["base", "pin_left", "pin_right"])
        self.assertIs(rig.instances[1].definition, rig.instances[2].definition)  # one definition, two instances
        self.assertEqual(rig.instances[1].move_mm, (-40.0, 0.0, 8.0))  # on the bore axis, at the top face
        self.assertTrue(v["parts.ok"])

    def test_duplicate_ids_are_caught_before_running(self):
        r = check_text(cad("const p1 = asm.place(pin, id: \"pin\");\nconst p2 = asm.place(pin, id: \"pin\");\n"
                           "const rig = asm.assembly([p1, p2]);"))
        self.assertEqual(r.diags.codes(), ["ASSEMBLY_ID_DUPLICATE"])

    def test_an_id_may_be_worked_out(self):
        """A loop names its parts ("hub_" + text(k)); a written id must still be a name."""
        r = check_text(cad("const n = \"pin\";\nconst p1 = asm.place(pin, id: n);"))
        self.assertEqual(r.diags.codes(), [])
        r = check_text(cad("const p1 = asm.place(pin, id: \"2pin\");"))
        self.assertEqual(r.diags.codes(), ["FEATURE_NAME_INVALID"])
        r = check_text(cad("const p1 = asm.place(pin, id: 2);"))
        self.assertEqual(r.diags.codes(), ["TYPE_MISMATCH"])

    def test_interference_is_measured(self):
        v = values(cad("const fat = cad.extrude(cad.circle(6 mm), 20 mm);\n"
                       "export const a = asm.assembly([b, asm.place(fat, id: \"fat\", at: [-40 mm, 0 mm, 0 mm])]);\n"
                       "export const ok = asm.clear(a);\nexport const vol = asm.overlap(a);"))
        self.assertFalse(v["parts.ok"])
        import math
        expect = (math.pi * 36 - math.pi * 16) * 8  # the ring between the 6 mm pin and the 4 mm bore, 8 mm tall
        self.assertAlmostEqual(v["parts.vol"].n * 1e9, expect, places=1)
        self.assertEqual(v["parts.a"].overlaps[0][:2], ("base", "fat"))

    def test_rotated_instance_moves_its_features(self):
        v = values(cad("export const s = asm.place(base, id: \"side\", at: [0 mm, 100 mm, 0 mm], rotate: 90 deg);\n"
                       "export const x = s.features.left.x;\nexport const y = s.features.left.y;"))
        self.assertAlmostEqual(v["parts.x"].n, 0.0)
        self.assertAlmostEqual(v["parts.y"].n, 0.100 - 0.040)

    def test_mounting_feature_must_exist(self):
        r = check_text(cad("const p = asm.place(pin, id: \"p\", at: b.features.middle);"))
        self.assertEqual(r.diags.codes(), ["FEATURE_REFERENCE_INVALID"])

    def test_instance_is_not_a_part(self):
        self.assertEqual(codes(cad("const v = cad.volume(b);")), ["TYPE_MISMATCH"])
        self.assertEqual(codes(cad("const a = asm.assembly([base]);")), ["TYPE_MISMATCH"])

    def test_build_writes_named_step(self):
        src = cad("const p1 = asm.place(pin, id: \"pin_left\", at: b.features.left);\n"
                  "export const rig = asm.assembly([b, p1]);")
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "rig.dp"
            f.write_text(src, encoding="utf-8")
            out = Path(tmp) / "out"
            self.assertEqual(main(["build", str(f), "--out", str(out)]), 0)
            step = (out / "parts_rig.step").read_text(encoding="utf-8", errors="replace")
            self.assertIn("pin_left", step)
            self.assertTrue((out / "parts_rig.stl").exists())


if __name__ == "__main__":
    unittest.main()
