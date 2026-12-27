"""std.balance: balancing robots (roadmap item 151). A two-wheeled inverted pendulum, its linear model, an LQR
controller designed at the control rate, and a nonlinear simulation that says whether it recovers.

    import std.balance as bal;
    export const bot = bal.wheeled(body: 1.2 kg, height: 80 mm, wheel: 40 mm, wheels: 0.1 kg,
                                   max_torque: 0.6 [N*m]);
    export const k = bal.lqr(bot, rate: 200 Hz, position: 200 mm, speed: 0.5 [m/s], tilt: 5 deg,
                             tilt_rate: 60 [deg/s]);
    export const ok = bal.check(k, tilt: 8 deg, duration: 3 s);           // pass / fail
    export const k_tilt = k.tilt;                                         // a number a @control module can use

State: wheel travel x, its speed, the body's tilt from upright (positive leaning forward) and its rate. Input: the
total wheel torque (both motors), positive driving forward; the body feels the opposite. The controller is
torque = -(k.position * x + k.speed * speed + k.tilt * tilt + k.tilt_rate * tilt_rate). Each weight is how far that
state may stray (Bryson's rule: Q = 1/allowed^2, R = 1/torque^2, torque defaulting to max_torque), so a smaller
allowance holds it tighter. The design is discrete (zero-order hold at `rate`), so the gains are the ones a tick at
that rate should use. The simulation integrates the full nonlinear equations (rigid body and wheels, no slip, no
friction or motor dynamics), holding each torque for a tick and clipping it at max_torque: it is a model's answer.
"""

from __future__ import annotations

import math

from . import typesys as T
from . import units

G = 9.80665
MIN_RATE_FACTOR = 10  # the loop at least ten times the fall's rate: slower designs balance only a perfect model
FORCE = units.dim(M=1, L=1, T=-2)  # N = N*m per m
TORQUE = units.dim(M=1, L=2, T=-2)
TORQUE_S = units.dim(M=1, L=2, T=-1)  # N*m per rad/s
MOMENTUM = units.dim(M=1, L=1, T=-1)  # N*m per m/s

T.OPAQUE_MEMBERS["Balancer"] = {"report": T.TEXT, "tip_time": T.QType(units.dim(T=1))}
T.OPAQUE_MEMBERS["BalanceGain"] = {"position": T.QType(FORCE), "speed": T.QType(MOMENTUM), "tilt": T.QType(TORQUE),
                                   "tilt_rate": T.QType(TORQUE_S), "stable": T.BOOL, "report": T.TEXT}
T.OPAQUE_MEMBERS["BalanceRun"] = {"recovered": T.BOOL, "max_tilt": T.ANGLE, "max_torque": T.QType(TORQUE),
                                  "settle": T.QType(units.dim(T=1)), "drift": T.QType(units.dim(L=1)), "report": T.TEXT}
T.NAMEABLE_OPAQUE.update({"Balancer", "BalanceGain"})

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "wheeled": (("body", "mass", True), ("height", "length", True), ("wheel", "length", True),
                ("wheels", "mass", True), ("body_inertia", "moment", False), ("wheel_inertia", "moment", False),
                ("max_torque", "torque", False)),
    "lqr": (("model", "any", True), ("rate", "frequency", True), ("position", "length", False),
            ("speed", "any", False), ("tilt", "angle", False), ("tilt_rate", "any", False), ("torque", "torque", False)),
    "simulate": (("gain", "any", True), ("tilt", "angle", True), ("duration", "time", False)),
    "check": (("gain", "any", True), ("tilt", "angle", True), ("duration", "time", False)),
}


class BalanceError(Exception):
    def __init__(self, code: str, message: str, help: str | None = None):
        super().__init__(message)
        self.code, self.help = code, help


# ------------------------------------------------------------------ small dense matrices (lists of rows)


def mat_mul(A, B):
    return [[sum(A[i][k] * B[k][j] for k in range(len(B))) for j in range(len(B[0]))] for i in range(len(A))]


def mat_add(A, B, s=1.0):
    return [[a + s * b for a, b in zip(ra, rb)] for ra, rb in zip(A, B)]


def transpose(A):
    return [list(r) for r in zip(*A)]


def eye(n):
    return [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]


def expm(A):
    """Matrix exponential: scaling and squaring with a 20-term Taylor series."""
    n = len(A)
    norm = max(sum(abs(x) for x in r) for r in A)
    s = max(0, int(math.ceil(math.log2(norm))) + 1) if norm > 0.5 else 0
    As = [[x / 2 ** s for x in r] for r in A]
    E, term = eye(n), eye(n)
    for k in range(1, 21):
        term = [[x / k for x in r] for r in mat_mul(term, As)]
        E = mat_add(E, term)
    for _ in range(s):
        E = mat_mul(E, E)
    return E


def discretize(A, B, dt):
    """Zero-order hold: exp([[A, B], [0, 0]] dt) = [[Ad, Bd], [0, I]]."""
    n, m = len(A), len(B[0])
    M = [[0.0] * (n + m) for _ in range(n + m)]
    for i in range(n):
        for j in range(n):
            M[i][j] = A[i][j] * dt
        for j in range(m):
            M[i][n + j] = B[i][j] * dt
    E = expm(M)
    return [r[:n] for r in E[:n]], [r[n:] for r in E[:n]]


def dlqr(Ad, Bd, Q, R):
    """Discrete LQR for one input: iterate the Riccati difference equation to its fixed point."""
    P = [r[:] for r in Q]
    At, Bt = transpose(Ad), transpose(Bd)
    for _ in range(100000):
        BtP = mat_mul(Bt, P)
        s = R + mat_mul(BtP, Bd)[0][0]
        K = [[x / s for x in mat_mul(BtP, Ad)[0]]]
        AtP = mat_mul(At, P)
        Pn = mat_add(mat_add(Q, mat_mul(AtP, Ad)), mat_mul(mat_mul(AtP, Bd), K), -1.0)
        diff = max(abs(a - b) for ra, rb in zip(P, Pn) for a, b in zip(ra, rb))
        P = Pn
        if diff <= 1e-12 * max(1.0, max(abs(x) for r in P for x in r)):
            return K[0], True
    return K[0], False


def decays(Acl, steps: int = 4096) -> bool:
    """True when the closed loop dies away: ||Acl^steps|| small (repeated squaring)."""
    M = [r[:] for r in Acl]
    k = 1
    while k < steps:
        M = mat_mul(M, M)
        k *= 2
        if max(abs(x) for r in M for x in r) > 1e12:
            return False
    return max(abs(x) for r in M for x in r) < 1e-6


# ------------------------------------------------------------------ the robot


class WheeledVal:
    def __init__(self, body, height, wheel, wheels, body_inertia, wheel_inertia, max_torque):
        self.M, self.l, self.r, self.mw = body, height, wheel, wheels
        # about the body's centre of mass; by default a uniform rod twice the height long (mass from axle to top)
        self.Ib = body_inertia if body_inertia is not None else body * height * height / 3
        self.Iw = wheel_inertia if wheel_inertia is not None else 0.5 * wheels * wheel * wheel  # solid discs
        self.max_torque = max_torque

    @property
    def a(self):
        return self.M + self.mw + self.Iw / (self.r * self.r)

    @property
    def b(self):
        return self.M * self.l

    @property
    def c(self):
        return self.Ib + self.M * self.l * self.l

    def linear(self):
        """A, B for state (x, x', tilt, tilt') and input total wheel torque, linearized upright."""
        a, b, c, r = self.a, self.b, self.c, self.r
        mgl = self.M * G * self.l
        D = a * c - b * b
        A = [[0, 1, 0, 0], [0, 0, -b * mgl / D, 0], [0, 0, 0, 1], [0, 0, a * mgl / D, 0]]
        B = [[0], [(c / r + b) / D], [0], [-(a + b / r) / D]]
        return [[float(x) for x in row] for row in A], [[float(x) for x in row] for row in B]

    def accel(self, s, tau):
        """Nonlinear: (x'', tilt'') from the state and the wheel torque."""
        _, v, th, w = s
        a, b, c, r = self.a, self.b, self.c, self.r
        m11, m12, m22 = a, b * math.cos(th), c
        f1 = tau / r + b * math.sin(th) * w * w
        f2 = self.M * G * self.l * math.sin(th) - tau
        D = m11 * m22 - m12 * m12
        return (m22 * f1 - m12 * f2) / D, (m11 * f2 - m12 * f1) / D

    def tip_time(self) -> float:
        """Time constant of the fall when nothing acts: 1 / sqrt of the unstable pole."""
        A, _ = self.linear()
        return 1.0 / math.sqrt(A[3][2])

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "report":
            return self.daponte_fmt()
        if name == "tip_time":
            return Q(self.tip_time(), units.dim(T=1))
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        lim = f", {self.max_torque:g} N*m at most" if self.max_torque else ""
        return (f"Balancer(two wheels of {self.r * 1000:g} mm under {self.M:g} kg at {self.l * 1000:g} mm; it tips with "
                f"a time constant of {self.tip_time() * 1000:.3g} ms{lim})")

    def daponte_key(self):
        return ("wheeled", self.M, self.l, self.r, self.mw, self.Ib, self.Iw, self.max_torque)


class GainVal:
    def __init__(self, model: WheeledVal, rate: float, K: list, converged: bool, stable: bool):
        self.model, self.rate, self.K, self.converged, self.stable = model, rate, K, converged, stable

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name in ("position", "speed", "tilt", "tilt_rate"):
            i = ("position", "speed", "tilt", "tilt_rate").index(name)
            return Q(self.K[i], (FORCE, MOMENTUM, TORQUE, TORQUE_S)[i])
        if name == "stable":
            return self.stable
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        k = self.K
        return (f"BalanceGain(at {self.rate:g} Hz: torque = -({k[0]:.4g} N/m * x + {k[1]:.4g} N*s * speed + "
                f"{k[2]:.4g} N*m/rad * tilt + {k[3]:.4g} N*m*s/rad * tilt rate); "
                + ("closed loop stable" if self.stable else "closed loop NOT stable") + ")")

    def daponte_key(self):
        return ("lqr", self.model.daponte_key(), self.rate, tuple(self.K))


class RunVal:
    def __init__(self, recovered, max_tilt, max_torque, settle, drift, fell_at, tilt0):
        self.recovered, self.max_tilt, self.max_torque = recovered, max_tilt, max_torque
        self.settle, self.drift, self.fell_at, self.tilt0 = settle, drift, fell_at, tilt0

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "recovered":
            return self.recovered
        if name == "max_tilt":
            return Q(self.max_tilt, units.DIMLESS, units.ANGLE)
        if name == "max_torque":
            return Q(self.max_torque, TORQUE)
        if name == "settle":
            return Q(self.settle, units.dim(T=1))
        if name == "drift":
            return Q(self.drift, units.dim(L=1))
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        start = f"from {math.degrees(self.tilt0):.3g} deg"
        if self.fell_at is not None:
            return f"BalanceRun({start}: fell at {self.fell_at:.3g} s)"
        if not self.recovered:
            return (f"BalanceRun({start}: still moving at the end (tilt up to {math.degrees(self.max_tilt):.3g} deg, "
                    f"torque up to {self.max_torque:.3g} N*m))")
        return (f"BalanceRun({start}: upright within 1 deg after {self.settle:.3g} s; tilt up to "
                f"{math.degrees(self.max_tilt):.3g} deg, torque up to {self.max_torque:.3g} N*m, drifting "
                f"{self.drift * 1000:.3g} mm)")

    def daponte_key(self):
        return ("balance_run", self.recovered, self.max_tilt, self.max_torque, self.settle, self.drift, self.fell_at)


def design(model: WheeledVal, rate: float, allow: list, torque: float) -> GainVal:
    A, B = model.linear()
    Ad, Bd = discretize(A, B, 1.0 / rate)
    Q = [[(1.0 / allow[i] ** 2 if i == j else 0.0) for j in range(4)] for i in range(4)]
    K, converged = dlqr(Ad, Bd, Q, 1.0 / torque ** 2)
    Acl = mat_add(Ad, mat_mul(Bd, [K]), -1.0)
    return GainVal(model, rate, K, converged, converged and decays(Acl))


def simulate(g: GainVal, tilt0: float, duration: float) -> RunVal:
    m, dt_c = g.model, 1.0 / g.rate
    sub = 10
    h = dt_c / sub
    s = [0.0, 0.0, tilt0, 0.0]
    t, max_tilt, max_tau, last_out, fell = 0.0, abs(tilt0), 0.0, 0.0, None
    steps = int(round(duration / dt_c))
    for k in range(steps):
        tau = -sum(ki * si for ki, si in zip(g.K, s))
        if m.max_torque:
            tau = max(-m.max_torque, min(m.max_torque, tau))
        max_tau = max(max_tau, abs(tau))
        for _ in range(sub):  # RK4 with the torque held for the tick
            def f(z):
                xa, ta = m.accel(z, tau)
                return [z[1], xa, z[3], ta]
            k1 = f(s)
            k2 = f([a + h / 2 * b for a, b in zip(s, k1)])
            k3 = f([a + h / 2 * b for a, b in zip(s, k2)])
            k4 = f([a + h * b for a, b in zip(s, k3)])
            s = [a + h / 6 * (p + 2 * q + 2 * r + w) for a, p, q, r, w in zip(s, k1, k2, k3, k4)]
            if abs(s[2]) > math.radians(60):
                break
        t = (k + 1) * dt_c
        max_tilt = max(max_tilt, abs(s[2]))
        if abs(s[2]) > math.radians(60):
            fell = t
            break
        if abs(s[2]) > math.radians(1):
            last_out = t
    recovered = fell is None and abs(s[2]) < math.radians(1) and abs(s[3]) < math.radians(10) and last_out < duration
    return RunVal(recovered, max_tilt, max_tau, last_out, abs(s[0]), fell, tilt0)


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn == "wheeled":
        return T.OpaqueType("Balancer")
    if fn == "lqr":
        arg, t = bound["model"]
        if not (isinstance(t, T.OpaqueType) and t.kind == "Balancer"):
            ck.diags.error("TYPE_MISMATCH", f"std.balance: 'model' must be a robot from bal.wheeled(...), found {t}",
                           arg.span)
            return T.ERROR
        for name, dim, example in (("speed", units.dim(L=1, T=-1), "0.5 [m/s]"),
                                   ("tilt_rate", units.dim(T=-1), "60 [deg/s]")):
            if name in bound and not ck._want_q(bound[name], T.QType(dim), example, name):
                return T.ERROR
        if "tilt_rate" in bound and bound["tilt_rate"][1].kind == units.FREQUENCY:
            ck.diags.error("TYPE_KIND_MISMATCH", "tilt_rate is a rate of turning, e.g. 60 [deg/s], not a frequency",
                           bound["tilt_rate"][0].span)
            return T.ERROR
        return T.OpaqueType("BalanceGain")
    arg, t = bound["gain"]
    if not (isinstance(t, T.OpaqueType) and t.kind == "BalanceGain"):
        ck.diags.error("TYPE_MISMATCH", f"std.balance: 'gain' must be a controller from bal.lqr(...), found {t}",
                       arg.span)
        return T.ERROR
    return T.OpaqueType("BalanceRun") if fn == "simulate" else T.OpaqueType("TestResult")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail
    from .std_test import TestVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "wheeled":
            vals = [a["body"].n, a["height"].n, a["wheel"].n, a["wheels"].n]
            if min(vals) <= 0:
                raise BalanceError("BALANCE_INVALID", "masses and lengths must be positive")
            mt = a["max_torque"].n if "max_torque" in a else None
            if mt is not None and mt <= 0:
                raise BalanceError("BALANCE_INVALID", "max_torque must be positive")
            return WheeledVal(*vals, a["body_inertia"].n if "body_inertia" in a else None,
                              a["wheel_inertia"].n if "wheel_inertia" in a else None, mt)
        if fn == "lqr":
            model: WheeledVal = a["model"]
            allow = [a["position"].n if "position" in a else 0.2, a["speed"].n if "speed" in a else 0.5,
                     a["tilt"].n if "tilt" in a else math.radians(5),
                     a["tilt_rate"].n if "tilt_rate" in a else math.radians(60)]
            torque = a["torque"].n if "torque" in a else (model.max_torque or 1.0)
            if a["rate"].n <= 0 or min(allow) <= 0 or torque <= 0:
                raise BalanceError("BALANCE_INVALID", "rate, allowances and torque must be positive")
            fall_hz = 1.0 / (2 * math.pi * model.tip_time())
            if a["rate"].n < MIN_RATE_FACTOR * fall_hz:
                raise BalanceError("BALANCE_UNSTABLE", f"{a['rate'].n:g} Hz is too slow: this robot tips with a time "
                                   f"constant of {model.tip_time() * 1000:.3g} ms, and a loop slower than ten times "
                                   f"that rate ({MIN_RATE_FACTOR * fall_hz:.3g} Hz) balances only a perfect model",
                                   help="raise the rate, or make the robot tip slower (a higher centre of mass)")
            g = design(model, a["rate"].n, allow, torque)
            if not g.converged:
                raise BalanceError("BALANCE_UNSTABLE", "the LQR design did not converge at this rate",
                                   help="raise the rate: a robot that tips fast needs a fast loop")
            return g
        g: GainVal = a["gain"]
        dur = a["duration"].n if "duration" in a else 3.0
        if dur <= 0:
            raise BalanceError("BALANCE_INVALID", "duration must be positive")
        run = simulate(g, a["tilt"].n, dur)
        if fn == "simulate":
            return run
        return TestVal("pass" if run.recovered else "fail", run.daponte_fmt()[len("BalanceRun("):-1])
    except BalanceError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None
