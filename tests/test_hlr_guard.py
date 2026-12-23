"""Blueprint projection cannot hang a build (roadmap item 177e): the exact hidden-line algorithm runs in a worker
process with a time limit, and a view it does not finish is drawn by the polygonal algorithm on a fine mesh."""

import unittest
from unittest import mock

import helpers  # noqa: F401 - puts src on the path

from daponte import std_cad


def bounds(polys):
    xs = [p[0] for poly in polys for p in poly]
    ys = [p[1] for poly in polys for p in poly]
    return round(max(xs) - min(xs), 2), round(max(ys) - min(ys), 2)


@unittest.skipUnless(std_cad.available(), "CadQuery is not installed")
class Guard(unittest.TestCase):
    def setUp(self):
        import cadquery as cq

        self.solid = cq.Workplane("XY").box(40, 30, 10).faces(">Z").workplane().hole(8).val()

    def test_worker_matches_the_exact_algorithm(self):
        from daponte import blueprint, hlr_worker

        here = blueprint.project_exact(self.solid, "front")
        there = hlr_worker.project(self.solid, "front")
        self.assertIsNotNone(there)
        self.assertEqual(len(there[0]), len(here[0]))
        self.assertEqual(bounds(there[0]), bounds(here[0]))

    def test_a_view_that_takes_too_long_is_drawn_from_a_mesh(self):
        from daponte import blueprint, hlr_worker

        self.assertIsNone(hlr_worker.project(self.solid, "top", timeout=0.0))  # gave up, worker replaced
        self.assertIsNotNone(hlr_worker.project(self.solid, "top"))           # a fresh worker answers
        with mock.patch.object(hlr_worker, "project", return_value=None):
            vis, hid = blueprint.project(self.solid, "front")
        exact = blueprint.project_exact(self.solid, "front")
        self.assertEqual(bounds(vis), bounds(exact[0]))  # the same outline, 40 x 10 mm
        self.assertTrue(hid)                             # the bore, hidden, still dashed

    def test_a_drawing_with_a_slow_view_draws_the_rest_side_by_side(self):
        """An ordinary part's views follow each other in one worker; when the first is slow, the others each get a
        worker of their own, which are closed afterwards. The lines are the same either way."""
        from daponte import blueprint, hlr_worker

        jobs = [(self.solid, v) for v in ("front", "top", "right", "iso")]
        in_turn = blueprint.project_all(jobs)
        with mock.patch.object(blueprint, "SLOW_VIEW_S", 0.0),                 mock.patch.object(hlr_worker, "project_many", wraps=hlr_worker.project_many) as many:
            side_by_side = blueprint.project_all(jobs)
        many.assert_called_once()
        self.assertEqual(hlr_worker._pool, [])  # the extra workers are gone
        for (v1, h1), (v2, h2) in zip(in_turn, side_by_side):
            self.assertEqual((len(v1), len(h1), bounds(v1)), (len(v2), len(h2), bounds(v2)))
        with mock.patch.object(hlr_worker, "project_many") as many:
            blueprint.project_all(jobs)
        many.assert_not_called()  # quick views: no extra workers

    def test_a_worker_that_fails_side_by_side_falls_back_for_its_view_only(self):
        from daponte import blueprint, hlr_worker

        jobs = [(self.solid, v) for v in ("front", "top", "right")]
        with mock.patch.object(blueprint, "SLOW_VIEW_S", 0.0),                 mock.patch.object(hlr_worker, "project_many", return_value=[None, hlr_worker.project(self.solid, "right")]):
            got = blueprint.project_all(jobs)
        exact = blueprint.project_exact(self.solid, "top")
        self.assertEqual(bounds(got[1][0]), bounds(exact[0]))  # drawn from the mesh: the same outline

    def test_polygonal_lines_lie_on_the_exact_ones(self):
        from daponte import blueprint

        poly = blueprint.project_poly(self.solid, "top")[0]
        exact = blueprint.project_exact(self.solid, "top")[0]
        self.assertEqual(bounds(poly), bounds(exact))
        segs = [(a, b) for line in exact for a, b in zip(line, line[1:])]

        def gap(p):  # from a point to the nearest exact segment
            best = float("inf")
            for (ax, ay), (bx, by) in segs:
                dx, dy = bx - ax, by - ay
                t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / (dx * dx + dy * dy or 1.0)))
                best = min(best, ((p[0] - ax - t * dx) ** 2 + (p[1] - ay - t * dy) ** 2) ** 0.5)
            return best

        far = max(gap(p) for line in poly for p in line[::3])
        self.assertLess(far, 0.5)  # every sampled polygonal point within half a millimetre of an exact line


if __name__ == "__main__":
    unittest.main()
