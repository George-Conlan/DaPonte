"""The regions a sketch's curves divide its plane into (roadmap item 191i, round two).

Onshape extrudes a sketch by its regions: the pieces of the plane its curves bound. Curves may cross or touch, so a
line across a circle makes two half discs and two overlapping circles make three pieces. This module splits each
line, arc and circle where it meets another, joins the pieces into the boundaries of the regions, and says which
regions lie inside which. A region is an outline with the outlines of its holes. The pieces keep the id of the
sketch curve they came from, so an Onshape query that names a region by its curves can be matched to it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

EPS = 1e-6  # mm: points closer than this are one point


class RegionError(Exception):
    """Curves whose regions this version cannot work out (lines lying along each other)."""


@dataclass
class Piece:
    """A part of one sketch curve between two points where it meets others: a line or an arc."""
    kind: str  # "line" or "arc"
    a: tuple
    b: tuple
    src: str  # the sketch curve's id
    centre: tuple = (0.0, 0.0)
    r: float = 0.0
    t0: float = 0.0  # an arc's start angle
    sweep: float = 0.0  # its signed sweep
    va: int = -1
    vb: int = -1
    poly: list = field(default_factory=list)  # a spline: points along it, from a to b
    spline: tuple = ()  # a spline: (the points it passes through, its end directions, its B-spline data)
    also: tuple = ()  # the ids of other curves lying along this same piece (lines drawn over each other)

    def at(self, s: float) -> tuple:
        """The point a fraction s of the way along (0 at a, 1 at b)."""
        if self.kind == "spline":
            return _along(self.poly, s)
        if self.kind == "line":
            return (self.a[0] + (self.b[0] - self.a[0]) * s, self.a[1] + (self.b[1] - self.a[1]) * s)
        t = self.t0 + self.sweep * s
        return (self.centre[0] + self.r * math.cos(t), self.centre[1] + self.r * math.sin(t))

    def length(self) -> float:
        if self.kind == "spline":
            return sum(math.dist(p, q) for p, q in zip(self.poly, self.poly[1:]))
        if self.kind == "line":
            return math.hypot(self.b[0] - self.a[0], self.b[1] - self.a[1])
        return abs(self.sweep) * self.r


def centripetal(pts) -> list:
    """The centripetal parameters of a spline's points, from 0 to 1: each step the square root of its length."""
    u = [0.0]
    for a, b in zip(pts, pts[1:]):
        u.append(u[-1] + math.dist(a, b) ** 0.5)
    return [x / u[-1] for x in u]


def bspline_at(pts, bs, t: float) -> tuple:
    """The point of the B-spline with poles `pts` and bs = (degree, whole knot vector, weights or none) at parameter
    t (de Boor's algorithm, on the poles times their weights when it is rational)."""
    p, ks, ws = bs
    n = len(pts)
    k = p
    while k < n - 1 and ks[k + 1] <= t:
        k += 1
    w = list(ws) if ws else [1.0] * n
    d = [(pts[j + k - p][0] * w[j + k - p], pts[j + k - p][1] * w[j + k - p], w[j + k - p]) for j in range(p + 1)]
    for r in range(1, p + 1):
        for j in range(p, r - 1, -1):
            lo, hi = ks[j + k - p], ks[j + 1 + k - r]
            a = (t - lo) / (hi - lo)
            d[j] = tuple((1.0 - a) * d[j - 1][c] + a * d[j][c] for c in range(3))
    return (d[p][0] / d[p][2], d[p][1] / d[p][2])


def bspline_piece(pts, bs, t0: float, t1: float) -> tuple:
    """The part of a B-spline from parameter t0 to t1 as a B-spline of its own, exactly: each end's knot inserted
    until it is repeated degree + 1 times (Boehm's algorithm), the poles between kept, and the knots then scaled to
    run from 0 to 1. Returns (poles, (degree, knots, weights))."""
    p, ks, ws = bs
    rational = bool(ws)
    hs = [(x * w, y * w, w) for (x, y), w in zip(pts, ws if rational else [1.0] * len(pts))]
    ks = list(ks)
    ends = []
    for u in (t0, t1):
        for kv in ks:  # an end at a knot already there is that knot
            if abs(kv - u) <= 1e-12 * max(1.0, abs(ks[-1] - ks[0])):
                u = kv
        while sum(1 for kv in ks if kv == u) < p + 1:
            n = len(hs)
            k = p
            while k < n - 1 and ks[k + 1] <= u:
                k += 1
            new = []
            for i in range(n + 1):
                if i <= k - p:
                    new.append(hs[i])
                elif i <= k:
                    a = (u - ks[i]) / (ks[i + p] - ks[i])
                    new.append(tuple((1.0 - a) * hs[i - 1][c] + a * hs[i][c] for c in range(3)))
                else:
                    new.append(hs[i - 1])
            hs = new
            ks = ks[:k + 1] + [u] + ks[k + 1:]
        ends.append(u)
    t0, t1 = ends
    first = min(i for i, kv in enumerate(ks) if kv == t0)
    last = max(i for i, kv in enumerate(ks) if kv == t1)
    sub = ks[first:last + 1]
    poles = hs[first:first + len(sub) - p - 1]
    span = sub[-1] - sub[0]
    knots = tuple((kv - sub[0]) / span for kv in sub)
    return ([(h[0] / h[2], h[1] / h[2]) for h in poles],
            (p, knots, tuple(h[2] for h in poles) if rational else ()))


def bspline_reversed(pts, bs) -> tuple:
    """The same B-spline run the other way: (poles, bs)."""
    p, ks, ws = bs
    a, b = ks[0], ks[-1]
    return list(pts)[::-1], (p, tuple(a + b - kv for kv in reversed(ks)), tuple(reversed(ws)))


def spline_points(pts, dirs=(), n: int = 96, bs=()) -> list:
    """Points along the spline through `pts`, as Da Ponte's cad.spline draws it: with `dirs` (its end derivatives,
    in mm, as Onshape gives them) the cubic with centripetal knots that leaves and arrives with them. With `bs`
    (degree, knots, weights), the B-spline whose poles are `pts`, at evenly spread parameters."""
    if bs:
        lo, hi = bs[1][bs[0]], bs[1][len(pts)]
        out = [bspline_at(pts, bs, lo + (hi - lo) * k / n) for k in range(n + 1)]
        out[0], out[-1] = tuple(pts[0]), tuple(pts[-1])
        return out
    import cadquery as cq

    vs = [cq.Vector(x, y, 0) for x, y in pts]
    if dirs:
        e = cq.Edge.makeSpline(vs, tangents=[cq.Vector(d[0], d[1], 0) for d in dirs], parameters=centripetal(pts),
                               scale=False)
    else:
        e = cq.Edge.makeSpline(vs)
    out = [(q.x, q.y) for q in (e.positionAt(k / n, mode="parameter") for k in range(n + 1))]
    out[0], out[-1] = tuple(pts[0]), tuple(pts[-1])
    return out


def _along(poly: list, s: float) -> tuple:
    """The point a fraction s of the way along a polyline (by its points, which the spline spreads evenly)."""
    if s <= 0:
        return poly[0]
    if s >= 1:
        return poly[-1]
    x = s * (len(poly) - 1)
    k = int(x)
    f = x - k
    return (poly[k][0] + (poly[k + 1][0] - poly[k][0]) * f, poly[k][1] + (poly[k + 1][1] - poly[k][1]) * f)


@dataclass
class Edge:
    """A piece run one way: from its a to its b, or back."""
    piece: Piece
    forward: bool

    @property
    def start(self):
        return self.piece.a if self.forward else self.piece.b

    @property
    def end(self):
        return self.piece.b if self.forward else self.piece.a

    def at(self, s: float) -> tuple:
        return self.piece.at(s if self.forward else 1 - s)

    @property
    def src(self) -> str:
        return self.piece.src


@dataclass
class Ring:
    """A closed boundary: edges end to end."""
    edges: list

    def points(self, n_arc: int = 16) -> list:
        pts = []
        for e in self.edges:
            k = 1 if e.piece.kind == "line" else 24 if e.piece.kind == "spline" else \
            max(2, int(n_arc * abs(e.piece.sweep) / math.pi) + 1)
            pts += [e.at(j / k) for j in range(k)]
        return pts

    def area(self) -> float:
        p = self.points()
        return sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(p, p[1:] + p[:1])) / 2

    def ids(self) -> set:
        return {e.src for e in self.edges} | {x for e in self.edges for x in e.piece.also}

    def inside(self, pt) -> bool:
        return _inside(pt, self.points(48))


@dataclass
class Face:
    outer: Ring
    holes: list = field(default_factory=list)
    component: int = 0

    def ids(self) -> set:
        out = set(self.outer.ids())
        for h in self.holes:
            out |= h.ids()
        return out


def _inside(pt, poly) -> bool:
    x, y = pt
    ins = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            ins = not ins
    return ins


def _on_sweep(t: float, t0: float, sweep: float, tol: float = 1e-9) -> bool:
    """Whether angle t lies on the arc from t0 through the signed sweep (its ends included)."""
    d = (t - t0) % (2 * math.pi) if sweep >= 0 else (t0 - t) % (2 * math.pi)
    if d > 2 * math.pi - tol:
        d = 0.0
    return d <= abs(sweep) + tol


def _frac(t: float, t0: float, sweep: float) -> float:
    """How far along an arc (0 to 1) the angle t lies."""
    d = (t - t0) % (2 * math.pi) if sweep >= 0 else (t0 - t) % (2 * math.pi)
    if d > 2 * math.pi - 1e-9:
        d = 0.0
    return d / abs(sweep)


# ------------------------------------------------------------------------------------------------ the curves


@dataclass
class _C:
    kind: str  # line, arc, circle
    id: str
    a: tuple = (0.0, 0.0)
    b: tuple = (0.0, 0.0)
    centre: tuple = (0.0, 0.0)
    r: float = 0.0
    t0: float = 0.0
    sweep: float = 2 * math.pi
    poly: list = field(default_factory=list)  # a spline: points along it
    spline: tuple = ()

    def point(self, s: float) -> tuple:
        if self.kind == "spline":
            return _along(self.poly, s)
        if self.kind == "line":
            return (self.a[0] + (self.b[0] - self.a[0]) * s, self.a[1] + (self.b[1] - self.a[1]) * s)
        t = self.t0 + self.sweep * s
        return (self.centre[0] + self.r * math.cos(t), self.centre[1] + self.r * math.sin(t))

    def param(self, p) -> float | None:
        """Where p lies along the curve (0 to 1), or None when it is not on it."""
        if self.kind == "spline":  # only its ends: a spline is not split (see _meet)
            return 0.0 if math.dist(p, self.a) < 10 * EPS else 1.0 if math.dist(p, self.b) < 10 * EPS else None
        if self.kind == "line":
            dx, dy = self.b[0] - self.a[0], self.b[1] - self.a[1]
            L2 = dx * dx + dy * dy
            s = ((p[0] - self.a[0]) * dx + (p[1] - self.a[1]) * dy) / L2
            L = math.sqrt(L2)
            if s < -EPS / L or s > 1 + EPS / L:
                return None
            q = self.point(s)
            return min(max(s, 0.0), 1.0) if math.hypot(p[0] - q[0], p[1] - q[1]) < 10 * EPS else None
        if abs(math.hypot(p[0] - self.centre[0], p[1] - self.centre[1]) - self.r) > 10 * EPS:
            return None
        t = math.atan2(p[1] - self.centre[1], p[0] - self.centre[0])
        if self.kind == "circle":
            return ((t - self.t0) % (2 * math.pi)) / (2 * math.pi)
        tol = EPS / max(self.r, EPS)
        if not _on_sweep(t, self.t0, self.sweep, tol):
            return None
        return min(1.0, _frac(t, self.t0, self.sweep))


def _segments(c: _C) -> list:
    """A spline as the short lines of its polyline (any other curve as itself)."""
    if c.kind != "spline":
        return [c]
    return [_C("line", c.id, p, q) for p, q in zip(c.poly, c.poly[1:]) if math.dist(p, q) > EPS]


def _meet(c: _C, d: _C) -> list:
    """The points where two curves meet (crossing or touching)."""
    if c.kind == "spline" or d.kind == "spline":
        # a spline meets others only at its own ends (one ending on a line's middle splits the line there)
        hits = _unique([p for a in _segments(c) for b in _segments(d) for p in _meet(a, b)])
        ends = [q for x in (c, d) if x.kind == "spline" for q in (x.a, x.b)]
        out = []
        for p in hits:
            near = [q for q in ends if math.dist(p, q) < 1e-3]
            if not near:
                raise RegionError("a spline that crosses another curve of the sketch isn't translated yet")
            q = near[0]
            if c.param(q) is not None and d.param(q) is not None:
                out.append(q)
        return _unique(out)
    if c.kind == "line" and d.kind == "line":
        (x1, y1), (x2, y2) = c.a, c.b
        (x3, y3), (x4, y4) = d.a, d.b
        den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
        L = math.hypot(x2 - x1, y2 - y1) * math.hypot(x4 - x3, y4 - y3)
        if abs(den) <= 1e-12 * L:  # parallel
            on = [p for p in (d.a, d.b) if c.param(p) is not None] + [p for p in (c.a, c.b) if d.param(p) is not None]
            far = [p for p in on if c.param(p) is not None and d.param(p) is not None]
            # lines along each other meet at the ends of their overlap: both are split there, and the pieces they
            # share are kept once (see arrange)
            return _unique(far)
        t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
        p = (x1 + t * (x2 - x1), y1 + t * (y2 - y1))
        return [p] if c.param(p) is not None and d.param(p) is not None else []
    if c.kind == "line":
        return _meet(d, c)
    if d.kind == "line":  # c round, d a line
        (x1, y1), (x2, y2) = d.a, d.b
        dx, dy = x2 - x1, y2 - y1
        fx, fy = x1 - c.centre[0], y1 - c.centre[1]
        A = dx * dx + dy * dy
        B = 2 * (fx * dx + fy * dy)
        C = fx * fx + fy * fy - c.r * c.r
        disc = B * B - 4 * A * C
        L = math.sqrt(A)
        # the line's distance from the centre against the radius, to tell a touch from a miss
        dist = abs(fx * dy - fy * dx) / L
        if dist > c.r + 10 * EPS:
            return []
        if abs(dist - c.r) <= 10 * EPS:
            s = -B / (2 * A)
            cand = [(x1 + s * dx, y1 + s * dy)]
        else:
            q = math.sqrt(max(disc, 0.0))
            cand = [(x1 + s * dx, y1 + s * dy) for s in ((-B - q) / (2 * A), (-B + q) / (2 * A))]
        return [p for p in cand if c.param(p) is not None and d.param(p) is not None]
    # two round curves
    (ax, ay), (bx, by) = c.centre, d.centre
    dd = math.hypot(bx - ax, by - ay)
    if dd < EPS:
        if abs(c.r - d.r) < EPS:
            if c.kind == "circle" or d.kind == "circle" or _arcs_overlap(c, d):
                raise RegionError("two arcs of the sketch lie along each other")
            return _unique([p for p in (c.a, c.b, d.a, d.b) if c.param(p) is not None and d.param(p) is not None])
        return []
    if dd > c.r + d.r + 10 * EPS or dd < abs(c.r - d.r) - 10 * EPS:
        return []
    a = (c.r * c.r - d.r * d.r + dd * dd) / (2 * dd)
    h2 = c.r * c.r - a * a
    ux, uy = (bx - ax) / dd, (by - ay) / dd
    mx, my = ax + a * ux, ay + a * uy
    if h2 <= (10 * EPS) ** 2 * 4:
        cand = [(mx, my)]
    else:
        h = math.sqrt(h2)
        cand = [(mx - h * uy, my + h * ux), (mx + h * uy, my - h * ux)]
    return [p for p in cand if c.param(p) is not None and d.param(p) is not None]


def _arcs_overlap(c: _C, d: _C) -> bool:
    for s in (0.25, 0.5, 0.75):
        if d.param(c.point(s)) is not None or c.param(d.point(s)) is not None:
            return True
    return False


def _unique(pts: list) -> list:
    out = []
    for p in pts:
        if not any(math.hypot(p[0] - q[0], p[1] - q[1]) < 10 * EPS for q in out):
            out.append(p)
    return out


def curves_of(curves) -> list:
    """The sketch's curves (onshape_features.Curve: line, arc through a point, circle) as this module's."""
    out = []
    for c in curves:
        if c.kind == "line":
            out.append(_C("line", c.id, c.a, c.b))
        elif c.kind == "circle":
            out.append(_C("circle", c.id, centre=c.a, r=c.r, t0=0.0, sweep=2 * math.pi))
        elif c.kind == "arc":
            t0, sweep = c.angles()
            out.append(_C("arc", c.id, c.a, c.b, c.centre, c.r, t0, sweep))
        elif c.kind == "spline":
            out.append(_C("spline", c.id, c.a, c.b, poly=spline_points(c.pts, c.dirs, bs=c.bs),
                          spline=(c.pts, c.dirs, c.bs)))
    return out


# --------------------------------------------------------------------------------------------- the arrangement


@dataclass
class Arrangement:
    faces: list  # Face: every bounded region
    crossing: bool  # whether any two curves meet anywhere but at the ends they share
    depth: list  # each face's component's nesting depth (0: not inside another component's region)


def arrange(curves) -> Arrangement:
    """The bounded regions of the curves (onshape_features.Curve, none construction)."""
    cs = curves_of(curves)
    splits: list = [[] for _ in cs]
    crossing = False
    for i in range(len(cs)):
        for j in range(i + 1, len(cs)):
            for p in _meet(cs[i], cs[j]):
                si, sj = cs[i].param(p), cs[j].param(p)
                splits[i].append(si)
                splits[j].append(sj)
                ends_i = cs[i].kind != "circle" and (si < 1e-9 or si > 1 - 1e-9)
                ends_j = cs[j].kind != "circle" and (sj < 1e-9 or sj > 1 - 1e-9)
                if not (ends_i and ends_j):
                    crossing = True
    # the pieces
    verts: list = []

    def vid(p) -> int:
        for k, q in enumerate(verts):
            if math.hypot(p[0] - q[0], p[1] - q[1]) < 10 * EPS:
                return k
        verts.append(p)
        return len(verts) - 1

    pieces = []
    for c, ss in zip(cs, splits):
        if c.kind == "circle":
            ts = sorted({round(s, 12) for s in ss})
            if len(ts) < 2:  # a circle met once or not at all: cut in two, to be a ring of two arcs
                base = ts[0] if ts else 0.0
                ts = [base, (base + 0.5) % 1.0]
                ts.sort()
            ts = ts + [ts[0] + 1.0]
        else:
            ts = sorted({0.0, 1.0} | {min(max(s, 0.0), 1.0) for s in ss})
        for s0, s1 in zip(ts, ts[1:]):
            if s1 - s0 < 1e-12:
                continue
            a, b = c.point(s0), c.point(s1)
            if c.kind == "spline":
                pc = Piece("spline", a, b, c.id, poly=list(c.poly), spline=c.spline)
            elif c.kind == "line":
                pc = Piece("line", a, b, c.id)
            else:
                pc = Piece("arc", a, b, c.id, c.centre, c.r, c.t0 + c.sweep * s0, c.sweep * (s1 - s0))
            if pc.length() < 10 * EPS:
                continue
            pc.va, pc.vb = vid(a), vid(b)
            pc.a, pc.b = verts[pc.va], verts[pc.vb]
            pieces.append(pc)
    # a line piece drawn twice (lines along each other) is one piece, which keeps both ids
    seen: dict = {}
    kept = []
    for pc in pieces:
        key = (pc.kind, frozenset((pc.va, pc.vb))) if pc.kind == "line" else None
        if key is not None and key in seen:
            first = seen[key]
            if pc.src != first.src and pc.src not in first.also:
                first.also = first.also + (pc.src,)
            continue
        if key is not None:
            seen[key] = pc
        kept.append(pc)
    pieces = kept
    # pieces with an end that meets nothing bound no region
    while True:
        deg: dict = {}
        for pc in pieces:
            deg[pc.va] = deg.get(pc.va, 0) + 1
            deg[pc.vb] = deg.get(pc.vb, 0) + 1
        keep = [pc for pc in pieces if deg[pc.va] > 1 and deg[pc.vb] > 1]
        if len(keep) == len(pieces):
            break
        pieces = keep
    # half edges, sorted round each point by the direction they leave it
    out_of: dict = {}
    halves = []
    twin = {}
    for pc in pieces:
        pair = (Edge(pc, True), Edge(pc, False))
        for e in pair:
            halves.append(e)
            out_of.setdefault(pc.va if e.forward else pc.vb, []).append(e)
        twin[id(pair[0])], twin[id(pair[1])] = pair[1], pair[0]

    def leaving(e: Edge) -> float:
        # a point a little way along: curves that leave in one direction (a line touching a circle) still part
        p0 = e.start
        L = e.piece.length()
        q = e.at(min(1e-3, 0.01 * L) / L)
        return math.atan2(q[1] - p0[1], q[0] - p0[0])

    for v, es in out_of.items():
        es.sort(key=leaving)
    vend = lambda e: e.piece.vb if e.forward else e.piece.va  # noqa: E731

    def nxt(e: Edge) -> Edge:
        es = out_of[vend(e)]
        t = twin[id(e)]
        k = next(i for i, g in enumerate(es) if g is t)
        return es[(k - 1) % len(es)]  # the next one clockwise from the way back: the face stays on the left

    seen: set = set()
    rings = []
    for e in halves:
        if id(e) in seen:
            continue
        ring, g = [], e
        while id(g) not in seen:
            seen.add(id(g))
            ring.append(g)
            g = nxt(g)
        rings.append(Ring(ring))
    # components: pieces joined through their points
    parent = list(range(len(verts)))

    def find(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for pc in pieces:
        parent[find(pc.va)] = find(pc.vb)
    comp = lambda r: find(r.edges[0].piece.va)  # noqa: E731
    outers = [r for r in rings if r.area() > 0]
    bounds = [r for r in rings if r.area() <= 0]  # each component's outside boundary
    faces = [Face(r, [], comp(r)) for r in outers]
    contained_by: dict = {}
    for b in bounds:
        p = b.edges[0].at(0.5)
        best = None
        for f in faces:
            if f.component == comp(b):
                continue
            if f.outer.inside(p) and (best is None or f.outer.area() < best.outer.area()):
                best = f
        if best is not None:
            # inside best's outline, but perhaps inside one of best's component's other faces' holes: the smallest
            # containing face is the right one, since faces of one component do not overlap
            best.holes.append(b)
            contained_by[comp(b)] = best.component
    depth = []
    for f in faces:
        d, c = 0, f.component
        while c in contained_by and d < 100:
            c = contained_by[c]
            d += 1
        depth.append(d)
    return Arrangement(faces, crossing, depth)


def merged(faces: list) -> list:
    """The outlines of several regions taken together: the regions that share a boundary joined into one, each
    as a Face (its outline and holes)."""
    # a half edge whose way back is also chosen lies between two chosen regions: it goes
    pieces_both = {}
    for f in faces:
        for r in [f.outer] + f.holes:
            for e in r.edges:
                pieces_both.setdefault(id(e.piece), set()).add(e.forward)
    keep = [e for f in faces for r in [f.outer] + f.holes for e in r.edges if len(pieces_both[id(e.piece)]) == 1]
    if not keep:
        raise RegionError("the chosen regions have no boundary")
    by_start: dict = {}
    for e in keep:
        by_start.setdefault(e.piece.va if e.forward else e.piece.vb, []).append(e)
    used: set = set()
    rings = []
    for e in keep:
        if id(e) in used:
            continue
        ring, g = [], e
        while id(g) not in used:
            used.add(id(g))
            ring.append(g)
            v = g.piece.vb if g.forward else g.piece.va
            cands = [h for h in by_start.get(v, []) if id(h) not in used]
            if not cands:
                break
            if len(cands) > 1:  # regions that touch at a point: keep turning the same way as the faces did
                back = math.atan2(g.at(1 - 1e-4)[1] - g.end[1], g.at(1 - 1e-4)[0] - g.end[0])

                def turn(h, back=back):
                    q = h.at(1e-4)
                    a = math.atan2(q[1] - h.start[1], q[0] - h.start[0])
                    return (back - a) % (2 * math.pi)

                cands.sort(key=turn)
            g = cands[0]
        rings.append(Ring(ring))
    outs = [r for r in rings if r.area() > 0]
    holes = [r for r in rings if r.area() <= 0]
    result = [Face(r, []) for r in outs]
    for h in holes:
        p = h.edges[0].at(0.5)
        best = None
        for f in result:
            if f.outer.inside(p) and (best is None or f.outer.area() < best.outer.area()):
                best = f
        if best is None:
            raise RegionError("a hole outside every chosen region")
        best.holes.append(h)
    return result


def simplified(ring: Ring) -> list:
    """A ring's edges with neighbouring pieces of one curve joined: [(kind, start, end, through, src, full)],
    `full` for a whole circle."""
    es = list(ring.edges)
    # start where the curve changes, so a run of one curve is not split across the ring's start
    if len({e.src for e in es}) > 1:
        k = next(i for i in range(len(es)) if es[i].src != es[i - 1].src)
        es = es[k:] + es[:k]
    runs = []
    for e in es:
        if runs and runs[-1][-1].src == e.src and runs[-1][-1].piece.kind == e.piece.kind:
            runs[-1].append(e)
        else:
            runs.append([e])
    out = []
    for run in runs:
        pc = run[0].piece
        if pc.kind == "spline":
            for e in run:  # each piece a whole spline, run its way: its points and directions that way too
                pts, dirs, bs = e.piece.spline
                if bs:
                    pts, bs = (list(pts), bs) if e.forward else bspline_reversed(pts, bs)
                else:
                    pts, dirs = (list(pts), list(dirs)) if e.forward else \
                        (list(pts)[::-1], [(-d[0], -d[1]) for d in list(dirs)[::-1]])
                out.append(("spline", e.start, e.end, (tuple(pts[1:-1]), tuple(dirs), bs), pc.src, False))
            continue
        if pc.kind == "line":
            out.append(("line", run[0].start, run[-1].end, None, pc.src, False))
            continue
        sweep = sum(abs(e.piece.sweep) for e in run)
        if len(runs) == 1 and abs(sweep - 2 * math.pi) < 1e-6:
            out.append(("circle", pc.centre, pc.r, None, pc.src, True))
            continue
        # the middle of the run, along the arc
        half, mid = sweep / 2, None
        for e in run:
            s = abs(e.piece.sweep)
            if half <= s + 1e-12:
                mid = e.at(half / s)
                break
            half -= s
        out.append(("arc", run[0].start, run[-1].end, mid, pc.src, False))
    return out


__all__ = ["Arrangement", "Face", "RegionError", "Ring", "arrange", "merged", "simplified"]
