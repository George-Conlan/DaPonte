"""std.vision (roadmap item 65; spec 9.7): camera geometry with distortion, pixel rays that are not points,
planar marker poses with reprojection error, and detection scores that are not probabilities."""

import math
import unittest

from helpers import check_text, evaluate, values, wrap

from daponte.std_vision import CameraVal

CAM = dict(name="wrist camera", width=640, height=480, fx=600.0, fy=610.0, cx=322.0, cy=238.0, frame=None,
           k1=-0.08, k2=0.01)


def corners_for(center, tilt_deg, size):
    """Project a square marker centred at `center` (m, camera frame), tilted about the camera's X axis."""
    cam = CameraVal(**CAM)
    a = math.radians(tilt_deg)
    h = size / 2
    out = []
    for X, Y in ((-h, h), (h, h), (h, -h), (-h, -h)):
        # marker X along camera X; marker Y up (camera -Y), tilted about X
        p = (center[0] + X, center[1] - Y * math.cos(a), center[2] + Y * math.sin(a))
        out.append(cam.project(p))
    return out


def model(body: str) -> str:
    return wrap(f"""frame cam;
frame base;
@sensor module eye {{
    import std.vision as vision;
    export const c = vision.camera(name: "wrist camera", width: 640, height: 480, fx: 600, fy: 610, cx: 322, cy: 238,
                                   k1: -0.08, k2: 0.01, frame: cam);
    {body}
}}""")


def pix(pts):
    return "[" + ", ".join(f"[{u!r}, {v!r}]" for u, v in pts) + "]"


class Vision(unittest.TestCase):
    def test_ray_and_projection_round_trip_through_distortion(self):
        v = values(model("export const p = vision.point_at(c, pixel: [500, 100], depth: 0.6 m);\n"
                         "export const back = vision.project(c, p);\nexport const r = vision.ray(c, pixel: [500, 100]);"))
        u, w = (x.n for x in v["eye.back"])
        self.assertAlmostEqual(u, 500, places=6)
        self.assertAlmostEqual(w, 100, places=6)
        self.assertAlmostEqual(v["eye.p"].xyz[2].n, 0.6)
        rx, ry, rz = (x.n for x in v["eye.r"].xyz)
        self.assertAlmostEqual(rx * rx + ry * ry + rz * rz, 1.0)

    def test_marker_pose_recovers_a_known_pose(self):
        corners = corners_for((0.05, -0.02, 0.40), 25, 0.04)
        v = values(model(f"export const m = vision.marker_pose(c, corners: {pix(corners)}, size: 40 mm, "
                         "score: 0.93, score_meaning: \"detector score\");\n"
                         "export const pos = m.position;\nexport const n = m.normal;\nexport const err = m.reprojection_error;"))
        x, y, z = (q.n for q in v["eye.pos"].xyz)
        self.assertAlmostEqual(x, 0.05, places=6)
        self.assertAlmostEqual(y, -0.02, places=6)
        self.assertAlmostEqual(z, 0.40, places=6)
        n = [q.n for q in v["eye.n"].xyz]
        a = math.radians(25)
        expect = (0.0, -math.sin(a), -math.cos(a))  # the face points back toward the camera
        for got, want in zip(n, expect):
            self.assertAlmostEqual(got, want, places=5)  # signed: the normal faces the camera
        self.assertLess(v["eye.err"].n, 1e-6)

    def test_score_is_not_a_probability_unless_calibrated(self):
        corners = pix(corners_for((0, 0, 0.4), 0, 0.04))
        r = check_text(model(f"const m = vision.marker_pose(c, corners: {corners}, size: 40 mm, score: 0.93, "
                             "score_meaning: \"detector score\");\nconst p = m.probability;"))
        self.assertEqual(r.diags.codes(), ["VISION_SCORE_NOT_PROBABILITY"])
        r = check_text(model(f"const m = vision.marker_pose(c, corners: {corners}, size: 40 mm, score: 0.93, "
                             "score_meaning: \"calibrated probability\");\nconst p = m.probability;"))
        self.assertEqual(r.diags.codes(), [])
        r = check_text(model(f"const m = vision.marker_pose(c, corners: {corners}, size: 40 mm, score: 0.93);"))
        self.assertEqual(r.diags.codes(), ["VISION_SCORE_MEANING_REQUIRED"])

    def test_pixels_and_points_are_checked(self):
        r = check_text(model("export const r = vision.ray(c, pixel: [700, 10]);"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["VISION_PIXEL_OUTSIDE"])
        r = check_text(model("export const q = vision.project(c, point(0 mm, 0 mm, -5 mm, frame: cam));"))
        evaluate(r)
        self.assertEqual(r.diags.codes(), ["VISION_BEHIND_CAMERA"])
        self.assertEqual(check_text(model("const q = vision.project(c, point(0 mm, 0 mm, 5 mm, frame: base));"))
                         .diags.codes(), ["FRAME_MISMATCH"])
        self.assertEqual(check_text(model("const r = vision.ray(c, pixel: [10 mm, 20 mm]);")).diags.codes(),
                         ["TYPE_MISMATCH"])


if __name__ == "__main__":
    unittest.main()
