"""A mirrored twin of an assembly as it would be built (asm.mirror), moved (asm.move) and merged (asm.merge): a
left arm from a right one."""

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
    import std.hardware as hw;
    const petg = mat.named("petg");
    // symmetric about its own XZ plane: the same part serves both sides
    const bar = mat.assign(cad.translate(cad.box(size: [40 mm, 10 mm, 10 mm]), x: 20 mm), petg);
    // an L with its foot to +Y and +Z: no plane of symmetry, so the left one is printed mirrored
    const ell = mat.assign(cad.union(cad.box(size: [20 mm, 4 mm, 4 mm]), cad.translate(cad.box(size: [4 mm, 12 mm, 4 mm]),
                                                                                   x: 8 mm, y: 4 mm, z: 2 mm)), petg);
    const right = asm.posable(asm.assembly([asm.place(bar, id: "link", at: [0 mm, 30 mm, 0 mm]),
                                            asm.place(ell, id: "hand", at: [50 mm, 30 mm, 0 mm])]),
        joints: [asm.joint(name: "yaw", at: [0 mm, 30 mm, 0 mm], axis: [0, 0, 1], parts: ["link", "hand"])]);
'''


def run(body):
    r = check_text(HEAD + body + "\n} }")
    if not r.ok:
        return None, r.diags.codes(), r
    ev = evaluate(r)
    return ({s.qualified.split(".")[-1]: v for s, v in ev.values} if ev.ok else None), r.diags.codes(), r


def box(inst):
    b = inst.placed.shape.val().BoundingBox()
    return tuple(round(v, 6) for v in (b.xmin, b.xmax, b.ymin, b.ymax, b.zmin, b.zmax))


@unittest.skipUnless(HAVE_CQ, "needs CadQuery")
class Mirror(unittest.TestCase):
    def test_a_mirrored_twin(self):
        v, codes, _ = run('''
    export const left = asm.mirror(right, plane: "xz", prefix: "left_");
    export const pair = asm.merge([right, left]);
    export const apart = asm.clear(pair);''')
        self.assertEqual(codes, [])
        r = {i.id: i for i in v["pair"].instances}
        self.assertEqual(sorted(r), ["hand", "left_hand", "left_link", "link"])
        for name in ("link", "hand"):
            a, b = box(r[name]), box(r["left_" + name])
            self.assertEqual((b[0], b[1], b[4], b[5]), (a[0], a[1], a[4], a[5]))
            self.assertEqual((b[2], b[3]), (-a[3], -a[2]))  # the mirror image across XZ
        self.assertIs(r["left_link"].definition, r["link"].definition)  # symmetric: the same part, turned
        self.assertIsNot(r["left_hand"].definition, r["hand"].definition)  # the L: a mirrored print
        for i in r.values():
            m = i.matrix
            det = (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
                   + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))
            self.assertAlmostEqual(det, 1.0, places=9)  # every placement a real rotation, never a reflection
        j = {k.name: k for k in v["pair"].joints}
        self.assertEqual(j["left_yaw"].at, (0.0, -30.0, 0.0))
        self.assertEqual(j["left_yaw"].axis, (-0.0, 0.0, -1.0))  # mirrored: turns the other way, as a mirror does
        self.assertEqual(j["left_yaw"].parts, ("left_link", "left_hand"))
        self.assertIs(v["apart"], True)

    def test_moved_and_overlapping(self):
        v, codes, _ = run('''
    export const pair = asm.merge([right, asm.move(asm.mirror(right, plane: "xz", prefix: "l_"), by: [0 mm, 60 mm, 0 mm])]);''')
        self.assertEqual(codes, [])
        self.assertTrue(v["pair"].overlaps)  # moved back onto the right one: they collide, and it says so

    def test_refused(self):
        _, codes, r = run('''
    const servo = asm.assembly([asm.place(hw.mg90s(), id: "s", orientation: rot_x(90 deg))]);
    export const pair = asm.merge([servo, asm.mirror(servo, plane: "xy", prefix: "l_")]);''')
        self.assertEqual(codes, [])  # a servo is symmetric across its width: mirrored by turning it
        _, codes, r = run("    export const pair = asm.merge([right, right]);")
        self.assertIn("ASSEMBLY_ID_DUPLICATE", codes)



class Symmetry(unittest.TestCase):
    """The symmetry test behind asm.mirror: a filleted bar (a finger's phalanx) is symmetric even when
    OCC's booleans leave slivers on its curved faces; a bump on one side is not."""

    def test_points(self):
        try:
            import cadquery as cq
        except ImportError:  # pragma: no cover
            self.skipTest("needs CadQuery")
        from daponte.std_assembly import _points_agree

        body = cq.Workplane("YZ").rect(17, 17).extrude(42).edges("|X").fillet(4).faces(">X").edges().fillet(2)
        pin = cq.Workplane("XZ").center(8.5, 0).circle(1.6).extrude(30, both=True)
        phalanx = body.cut(pin).val()
        self.assertTrue(_points_agree(phalanx, 1))  # across the XZ plane: left and right alike
        lopsided = body.union(cq.Workplane("XY").box(10, 6, 6).translate((20, 9, 0))).val()
        self.assertFalse(_points_agree(lopsided, 1))
        self.assertFalse(_points_agree(phalanx, 0))  # not across YZ: the finger runs from x = 0 to 42 mm


if __name__ == "__main__":
    unittest.main()
