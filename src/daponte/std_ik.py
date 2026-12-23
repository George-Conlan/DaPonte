"""std.ik: inverse kinematics that runs on the robot (roadmap item 150).

    import std.ik as ik;
    export const reach = ik.solver(arm, iterations: 30, tolerance: 0.5 mm);        // a chain
    export const foot = ik.solver(body, branch: "front_left");                       // one branch of a tree
    export const q = ik.solve(foot, target: [120 mm, 60 mm, -80 mm], seed: [0 deg, 30 deg, -60 deg]);
    export const fast = ik.check(foot, samples: 500, spread: 20 deg);                // pass / fail

`ik.solver` fixes the chain (from the robot's design values), the iteration cap, the tolerance and the damping, so
its cost is fixed: a body board built with `fw.body(..., ik: [foot])` runs this same solver, so the brain can send
tool or foot positions. `ik.solve` runs it here, step for step as the board does. `ik.check` samples the joint space,
takes each sample's tool point as a target, starts from the sample moved up to `spread` away (as a robot tracking a
moving target starts from its last answer), and passes when every target is reached within the cap; it reports the
worst iteration count, and the share reached from the joints' midpoints as well. Position only (three coordinates):
a chain with more joints than that has the extra freedom settled by the seed.
"""

from __future__ import annotations

import math
import random

from . import typesys as T
from . import units
from .ik_code import Chain, Joint, forward, solve

L = units.dim(L=1)

T.OPAQUE_MEMBERS["IkSolver"] = {"joints": T.INT, "report": T.TEXT}
T.OPAQUE_MEMBERS["IkResult"] = {"q": T.ArrayType(T.ANGLE), "reached": T.BOOL, "error": T.QType(L), "iterations": T.INT,
                                "point": T.ArrayType(T.QType(L))}
T.NAMEABLE_OPAQUE.update({"IkSolver"})

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "solver": (("robot", "robot_or_tree", True), ("branch", "text_literal", False), ("iterations", "count", False),
               ("tolerance", "length", False), ("damping", "length", False)),
    "solve": (("solver", "any", True), ("target", "length3", True), ("seed", "angles", False)),
    "check": (("solver", "any", True), ("samples", "count", False), ("spread", "angle", False),
              ("seed", "count", False)),
}


class IkError(Exception):
    def __init__(self, code: str, message: str, help: str | None = None):
        super().__init__(message)
        self.code, self.help = code, help


class SolverVal:
    def __init__(self, chain: Chain, names: list[str]):
        self.chain, self.names = chain, names

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "joints":
            return Q(self.chain.n, units.DIMLESS)
        if name == "report":
            return self.daponte_fmt()
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        c = self.chain
        return (f"IkSolver({c.name}: {c.n} joints ({', '.join(self.names)}), at most {c.iterations} iterations, "
                f"within {c.tolerance * 1000:g} mm, damping {c.damping * 1000:g} mm)")

    def daponte_key(self):
        c = self.chain
        return ("ik", c.name, c.mount, c.mount_R, tuple(tuple(vars(j).items()) for j in c.joints), c.tool,
                c.iterations, c.tolerance, c.damping)

    def midpoint(self) -> list[float]:
        return [(j.lo + j.hi) / 2 for j in self.chain.movable]


class ResultVal:
    def __init__(self, q, iterations, reached, err, point):
        self.q, self.iterations, self.reached, self.err, self.point = q, iterations, reached, err, point

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "q":
            return [Q(v, units.DIMLESS, units.ANGLE) for v in self.q]
        if name == "reached":
            return self.reached
        if name == "error":
            return Q(self.err, L)
        if name == "iterations":
            return Q(self.iterations, units.DIMLESS)
        if name == "point":
            return [Q(c, L) for c in self.point]
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        qs = ", ".join(f"{math.degrees(v):.4g} deg" for v in self.q)
        state = "reached" if self.reached else f"not reached ({self.err * 1000:.3g} mm away)"
        return f"IkResult([{qs}], {state} in {self.iterations} iterations)"

    def daponte_key(self):
        return ("ik_result", tuple(self.q), self.iterations, self.reached, self.err)


def chain_of(robot, branch: str | None, iterations: int, tolerance: float, damping: float) -> tuple[Chain, list]:
    ident = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    if hasattr(robot, "branches"):
        names = [b.name for b in robot.branches]
        if branch is None:
            raise IkError("IK_INVALID", "a tree has several chains: name one", help="branch: " + " | ".join(
                f'"{n}"' for n in names))
        b = next((x for x in robot.branches if x.name == branch), None)
        if b is None:
            raise IkError("IK_INVALID", f"no branch '{branch}'", help="branches: " + ", ".join(names))
        if b.parent != "base":
            raise IkError("IK_INVALID", f"branch '{branch}' is mounted on '{b.parent}': this build solves branches "
                          "mounted on the base")
        mount, R, joints, tool, name = b.mount, tuple(tuple(float(x) for x in r) for r in b.rotate), b.joints, b.tool, \
            b.name
    else:
        if branch is not None:
            raise IkError("IK_INVALID", "branch: names a branch of a tree; this robot is a chain")
        mount, R, joints, tool, name = (0.0, 0.0, 0.0), ident, robot.joints, robot.tool, "chain"
    out = []
    for j in joints:
        if j.kind == "prismatic":
            raise IkError("IK_INVALID", f"joint '{j.name}' is prismatic: this build's solver takes revolute joints")
        lo, hi = (j.lower.n, j.upper.n) if j.kind != "fixed" else (0.0, 0.0)
        out.append(Joint(j.kind, j.axis, tuple(c.n for c in j.offset), j.zero if j.kind != "fixed" else 0.0, lo, hi))
    ch = Chain(name, tuple(float(c) for c in mount), R, out, tuple(c.n for c in tool), iterations, tolerance, damping)
    prefix = f"{name}." if hasattr(robot, "branches") else ""  # a tree's joints are "<branch>.<joint>"
    return ch, [prefix + j.name for j in joints if j.kind != "fixed"]


def check(s: SolverVal, samples: int, spread: float, seed: int):
    rng = random.Random(seed)
    mov = s.chain.movable
    worst, reached, home, missed = 0, 0, 0, None
    mid = s.midpoint()
    for _ in range(samples):
        q = [rng.uniform(j.lo, j.hi) for j in mov]
        p = forward(s.chain, q)[0]
        start = [min(max(v + rng.uniform(-spread, spread), j.lo), j.hi) for v, j in zip(q, mov)]
        _, it, ok, err = solve(s.chain, p, start)
        if ok:
            reached += 1
            worst = max(worst, it)
        elif missed is None:
            missed = (q, err)
        home += solve(s.chain, p, mid)[2]
    return reached, worst, home, missed


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn == "solver":
        return T.OpaqueType("IkSolver")
    arg, t = bound["solver"]
    if not (isinstance(t, T.OpaqueType) and t.kind == "IkSolver"):
        ck.diags.error("TYPE_MISMATCH", f"std.ik: 'solver' must be a solver from ik.solver(...), found {t}", arg.span)
        return T.ERROR
    return T.OpaqueType("IkResult") if fn == "solve" else T.OpaqueType("TestResult")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail
    from .std_test import TestVal

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "solver":
            its = int(a["iterations"].n) if "iterations" in a else 30
            tol = a["tolerance"].n if "tolerance" in a else 0.0005
            damp = a["damping"].n if "damping" in a else 0.01
            if not 1 <= its <= 1000 or tol <= 0 or damp < 0:
                raise IkError("IK_INVALID", "iterations is 1..1000, tolerance positive, damping not negative")
            ch, names = chain_of(a["robot"], a.get("branch"), its, tol, damp)
            if ch.n == 0:
                raise IkError("IK_INVALID", f"{ch.name} has no movable joints")
            return SolverVal(ch, names)
        s: SolverVal = a["solver"]
        if fn == "solve":
            seed = [v.n for v in a["seed"]] if "seed" in a else s.midpoint()
            if len(seed) != s.chain.n:
                raise IkError("IK_INVALID", f"seed has {len(seed)} angles; {s.chain.name} has {s.chain.n} joints",
                              help="joints: " + ", ".join(s.names))
            target = tuple(c.n for c in a["target"])
            q, it, ok, err = solve(s.chain, target, seed)
            return ResultVal(q, it, ok, err, forward(s.chain, q)[0])
        n = int(a["samples"].n) if "samples" in a else 500
        spread = a["spread"].n if "spread" in a else math.radians(20)
        if n < 1 or spread < 0:
            raise IkError("IK_INVALID", "samples must be at least 1, spread not negative")
        reached, worst, home, missed = check(s, n, spread, int(a["seed"].n) if "seed" in a else 1)
        text = (f"{reached}/{n} targets reached within {s.chain.iterations} iterations from up to "
                f"{math.degrees(spread):.3g} deg away (worst {worst}); {home}/{n} from the joints' midpoints")
        if missed is not None:
            q, err = missed
            text += ("; first missed: joints [" + ", ".join(f"{math.degrees(v):.4g}" for v in q) + f"] deg, "
                     f"{err * 1000:.3g} mm short")
        return TestVal("pass" if reached == n else "fail", text)
    except IkError as err:
        raise _fail(err.code, str(err), e.span, help=err.help) from None
