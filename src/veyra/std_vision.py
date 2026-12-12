"""std.vision: camera geometry and marker poses (spec 9.7; roadmap item 65).

Inside a `@sensor` module:

    frame cam;
    import std.vision as vision;
    const c920 = vision.camera(name: "wrist camera", width: 640, height: 480, fx: 600, fy: 600, cx: 320, cy: 240,
                               k1: -0.1, frame: cam);
    export const toward = vision.ray(c920, pixel: [400, 260]);               // Direction<cam>
    export const cup = vision.point_at(c920, pixel: [400, 260], depth: 0.45 m);  // needs depth: a pixel is a ray
    export const tag = vision.marker_pose(c920, corners: [[...], [...], [...], [...]], size: 40 mm,
                                          score: 0.93, score_meaning: "detector score");

Camera frame (OpenCV convention): +X right in the image, +Y down, +Z along the optical axis, origin at the
optical centre. Pixels are plain numbers. Radial distortion follows Brown's model with k1, k2.
A pixel alone is a ray, never a 3D point: `point_at` needs a depth. Marker corners are given in the
order top-left, top-right, bottom-right, bottom-left of the marker; the pose comes from the planar
homography they define, with the reprojection error reported. A detector's score is only a probability
when its meaning says it was calibrated (`score_meaning: "calibrated probability"`); otherwise asking
for `.probability` is an error before anything runs. Finding markers in images needs a detector
(OpenCV), which is not part of this slice: corners are supplied as data.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import typesys as T
from . import units

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "camera": (("name", "text", True), ("width", "count", True), ("height", "count", True), ("fx", "scalar", True),
               ("fy", "scalar", True), ("cx", "scalar", True), ("cy", "scalar", True), ("frame", "frame", True),
               ("k1", "scalar", False), ("k2", "scalar", False)),
    "ray": (("camera", "camera", True), ("pixel", "pixel", True)),
    "point_at": (("camera", "camera", True), ("pixel", "pixel", True), ("depth", "length", True)),
    "project": (("camera", "camera", True), ("point", "point", True)),
    "marker_pose": (("camera", "camera", True), ("corners", "pixels4", True), ("size", "length", True),
                    ("score", "scalar", False), ("score_meaning", "score_meaning", False)),
}


class VisionError(Exception):
    def __init__(self, code: str, message: str, help: str | None = None):
        super().__init__(message)
        self.code = code
        self.help = help


@dataclass
class CameraVal:
    name: str
    width: int
    height: int
    fx: float
    fy: float
    cx: float
    cy: float
    frame: object
    k1: float = 0.0
    k2: float = 0.0

    def distort(self, x: float, y: float) -> tuple[float, float]:
        r2 = x * x + y * y
        f = 1 + self.k1 * r2 + self.k2 * r2 * r2
        return x * f, y * f

    def undistort(self, xd: float, yd: float) -> tuple[float, float]:
        x, y = xd, yd
        for _ in range(50):  # fixed-point iteration; converges for the mild distortion of normal lenses
            r2 = x * x + y * y
            f = 1 + self.k1 * r2 + self.k2 * r2 * r2
            nx, ny = xd / f, yd / f
            if abs(nx - x) < 1e-14 and abs(ny - y) < 1e-14:
                return nx, ny
            x, y = nx, ny
        return x, y

    def normalized(self, u: float, v: float) -> tuple[float, float]:
        if not (0 <= u <= self.width and 0 <= v <= self.height):
            raise VisionError("VISION_PIXEL_OUTSIDE", f"pixel ({u:g}, {v:g}) is outside {self.name}'s "
                              f"{self.width} × {self.height} image")
        return self.undistort((u - self.cx) / self.fx, (v - self.cy) / self.fy)

    def project(self, p: tuple) -> tuple[float, float]:
        x, y, z = p
        if z <= 1e-12:
            raise VisionError("VISION_BEHIND_CAMERA", f"the point is not in front of {self.name} (z = {z:g} m)")
        xd, yd = self.distort(x / z, y / z)
        return self.fx * xd + self.cx, self.fy * yd + self.cy


@dataclass
class MarkerVal:
    position: tuple  # m, camera frame (marker centre)
    normal: tuple  # unit vector out of the marker face, camera frame
    reprojection: float  # px, RMS over the four corners
    score: float | None
    meaning: str


def _solve8(a, b):
    from .std_dynamics import _solve
    from .std_mechanics import MechError
    try:
        return _solve(a, b)
    except MechError:  # item 179b: not the mass matrix's message
        raise VisionError("VISION_CAMERA_INVALID", "the marker's corners are degenerate (three in a line, or two the same): no pose fits them") from None


def marker_pose(cam: CameraVal, corners: list, size: float) -> tuple[tuple, tuple, float]:
    """Planar pose from four corners: homography from marker plane (metres) to normalized image points."""
    h = size / 2
    obj = [(-h, h), (h, h), (h, -h), (-h, -h)]  # top-left, top-right, bottom-right, bottom-left (marker Y up)
    img = [cam.normalized(u, v) for u, v in corners]
    a, b = [], []
    for (X, Y), (x, y) in zip(obj, img):
        a.append([X, Y, 1, 0, 0, 0, -x * X, -x * Y])
        b.append(x)
        a.append([0, 0, 0, X, Y, 1, -y * X, -y * Y])
        b.append(y)
    hv = _solve8(a, b) + [1.0]
    H = [hv[0:3], hv[3:6], hv[6:9]]
    c1 = [H[0][0], H[1][0], H[2][0]]
    c2 = [H[0][1], H[1][1], H[2][1]]
    c3 = [H[0][2], H[1][2], H[2][2]]
    lam = 2 / (math.sqrt(sum(x * x for x in c1)) + math.sqrt(sum(x * x for x in c2)))
    if c3[2] * lam < 0:
        lam = -lam  # the marker is in front of the camera
    r1 = [x * lam for x in c1]
    r2 = [x * lam for x in c2]
    t = [x * lam for x in c3]
    r3 = [r1[1] * r2[2] - r1[2] * r2[1], r1[2] * r2[0] - r1[0] * r2[2], r1[0] * r2[1] - r1[1] * r2[0]]
    n3 = math.sqrt(sum(x * x for x in r3))
    normal = tuple(x / n3 for x in r3)
    err = 0.0
    for (X, Y), (u, v) in zip(obj, corners):
        p = tuple(r1[i] * X + r2[i] * Y + t[i] for i in range(3))
        pu, pv = cam.project(p)
        err += (pu - u) ** 2 + (pv - v) ** 2
    return tuple(t), normal, math.sqrt(err / 4)


# ------------------------------------------------------------------ checker and evaluator hooks


def _register_members() -> None:
    T.OPAQUE_MEMBERS["MarkerPose"] = {"distance": T.QType(units.dim(L=1)), "reprojection_error": T.SCALAR,
                                      "score": T.SCALAR}


_register_members()


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn == "camera":
        return T.CameraType(bound["frame"][1].sym)  # type: ignore[attr-defined]
    cam_t: T.CameraType = bound["camera"][1]  # type: ignore[assignment]
    if fn == "ray":
        return T.FramedType("Direction", cam_t.frame)
    if fn == "point_at":
        return T.FramedType("Point", cam_t.frame)
    if fn == "project":
        pt = bound["point"][1]
        if pt.frame is not cam_t.frame:  # type: ignore[attr-defined]
            ck.diags.error("FRAME_MISMATCH", f"the point is in '{pt.frame.name}', but the camera sees in "  # type: ignore[attr-defined]
                           f"'{cam_t.frame.name}'", bound["point"][0].span,  # type: ignore[attr-defined]
                           help="transform it into the camera frame first")
            return T.ERROR
        return T.ArrayType(T.SCALAR)
    meaning = bound["score_meaning"][0].value.value if "score_meaning" in bound else None
    if "score" in bound and meaning is None:
        ck.diags.error("VISION_SCORE_MEANING_REQUIRED", "a detection score needs score_meaning: what the number "
                       "means", bound["score"][0].span,
                       help='e.g. score_meaning: "detector score" (uncalibrated) or "calibrated probability"')
        return T.ERROR
    return T.MarkerPoseType(cam_t.frame, meaning == "calibrated probability")


def call(ev, fn: str, e, env, owner):
    from .evaluator import Q, Vec3, _fail

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "camera":
            w, h = int(a["width"].n), int(a["height"].n)
            if w <= 0 or h <= 0 or a["fx"].n <= 0 or a["fy"].n <= 0:
                raise VisionError("VISION_CAMERA_INVALID", "image size and focal lengths must be positive")
            return CameraVal(a["name"], w, h, a["fx"].n, a["fy"].n, a["cx"].n, a["cy"].n, a["frame"],
                             a["k1"].n if "k1" in a else 0.0, a["k2"].n if "k2" in a else 0.0)
        cam: CameraVal = a["camera"]
        L = units.dim(L=1)
        if fn in ("ray", "point_at"):
            u, v = (p.n for p in a["pixel"])
            x, y = cam.normalized(u, v)
            if fn == "ray":
                n = math.sqrt(x * x + y * y + 1)
                return Vec3("Direction", cam.frame, tuple(Q(c / n, units.DIMLESS) for c in (x, y, 1.0)))
            d = a["depth"].n
            if d <= 0:
                raise VisionError("VISION_BEHIND_CAMERA", "depth must be positive (in front of the camera)")
            return Vec3("Point", cam.frame, tuple(Q(c * d, L, None, units.lookup("mm")) for c in (x, y, 1.0)))
        if fn == "project":
            u, v = cam.project(tuple(c.n for c in a["point"].xyz))
            return [Q(u, units.DIMLESS), Q(v, units.DIMLESS)]
        corners = [tuple(c.n for c in pt) for pt in a["corners"]]
        if len(corners) != 4:
            raise VisionError("VISION_CAMERA_INVALID", "a marker needs exactly four corners")
        pos, normal, err = marker_pose(cam, corners, a["size"].n)
        meaning = a.get("score_meaning") or ""
        return MarkerVal(pos, normal, err, a["score"].n if "score" in a else None, meaning)
    except VisionError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None
