"""FEA driven to an answer (roadmap item 176): `converge:` refines until the result settles. A bar's first natural
frequency converges, and the last three meshes say where it is heading; the same bar clamped on one face has a peak
stress at the clamp's edge that grows with every refinement while its displacement settles: it is singular, and a
check against it fails, by name, rather than staying unknown."""

import unittest

from helpers import check_text, evaluate

from daponte import std_fea as F

OK, WHY = F.available()

PARTS = """module t { export @cad module parts {
    import std.cad as cad;
    import std.material as mat;
    export const p = mat.assign(cad.translate(cad.box(size: [60 mm, 10 mm, 10 mm]), x: 30 mm),
                                mat.named("6061-t6"));
}
export @test module check {
    import std.fea as fea;
"""


def static(extra: str = "") -> str:
    return PARTS + f"""    export const s = fea.static(part: parts.p, supports: ["-x"],
        loads: [fea.force(on: "+x", force: [0 N, 0 N, -50 N])], mesh: 3 mm, levels: 3{extra});
    export const ok = fea.check(s, min_safety: 2);
}} }}"""


def modal(extra: str = "") -> str:
    return PARTS + f"""    export const s = fea.modal(part: parts.p, supports: ["-x"], mesh: 4 mm, levels: 3{extra});
}} }}"""


def run(src: str):
    r = check_text(src)
    assert r.ok, [d.render() for d in r.diags]
    ev = evaluate(r)
    assert ev.ok, [d.render() for d in r.diags]
    return {s.qualified.split(".")[-1]: v for s, v in ev.values}


@unittest.skipUnless(OK, WHY)
class Converge(unittest.TestCase):
    def test_frequency_converges(self):
        s = run(modal(", converge: 5, tolerance: 0.01"))["s"]
        self.assertTrue(s.converged, s.report())
        self.assertFalse(s.singular)
        self.assertIsNotNone(s.extrapolated, s.report())  # where the frequency is heading
        self.assertLess(abs(s.extrapolated - s.fine.value) / s.extrapolated, 0.01)

    def test_clamped_edge_is_singular(self):
        # a face held fully fixed: its edges are a stress singularity, the peak growing with every refinement; it is
        # the ideal rigid support's, not the part's, so the check says to judge the stress away from the support
        v = run(static(", converge: 4, tolerance: 0.1"))
        s = v["s"]
        self.assertTrue(s.singular, s.report())
        self.assertTrue(s.at_support, s.report())
        self.assertIn("singular at a support", s.report())
        self.assertEqual(v["ok"].status, "unknown")
        self.assertIn("judge the stress away from the support", v["ok"].message)

    def test_too_few(self):
        r = check_text(static(", converge: 2"))
        evaluate(r)
        self.assertIn("FEA_SOLVER_FAILED", r.diags.codes())


class More(unittest.TestCase):
    def test_more(self):
        L = F.Level
        done = [L(3, 1, 100, 10.0), L(2, 1, 300, 11.0)]
        self.assertTrue(F._more(done, 1, 3, 0, 0.05))  # still within levels
        self.assertFalse(F._more(done + [L(1.3, 1, 900, 11.2)], 2, 3, 0, 0.05))  # levels done, not converging
        self.assertTrue(F._more(done + [L(1.3, 1, 900, 12.0)], 2, 3, 6, 0.05))  # still moving 8%
        self.assertFalse(F._more(done + [L(1.3, 1, 900, 11.02)], 2, 3, 6, 0.05))  # settled
        self.assertFalse(F._more(done + [L(1.3, 1, 200_000, 12.0)], 2, 3, 6, 0.05))  # the next would be too big


if __name__ == "__main__":
    unittest.main()
