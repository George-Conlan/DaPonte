"""std.scenario: seeded random sweeps that record what they sampled (spec 9.6; roadmap item 54).

Inside an `@sim` module:

    import std.scenario as scn;
    export const sweep = scn.sweep(mo.reach, kp: 50 [N*m/rad], samples: 40, seed: 3,
                                   payload: scn.uniform(0 g, 200 g),
                                   start_offset: scn.normal(0 deg, 1 deg),
                                   friction: scn.uniform(0 [N*m], 0.05 [N*m]));
    // sweep.worst, sweep.mean, sweep.p95: tracking error; sweep.sampled says exactly what was sampled

Every sample is an independent draw (no correlations are modelled); the record lists each distribution,
the seed and the sample count. A sweep establishes results for the cases it ran, nothing stronger.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from . import typesys as T
from . import units

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "uniform": (("low", "quantity", True), ("high", "quantity", True)),
    "normal": (("mean", "quantity", True), ("sigma", "quantity", True)),
    "sweep": (("path", "trajectory", True), ("kp", "stiffness", True), ("samples", "count", True),
              ("seed", "count", True), ("payload", "distribution", False), ("start_offset", "distribution", False),
              ("friction", "distribution", False), ("max_torque", "torques", False)),
}


@dataclass
class DistVal:
    kind: str  # "uniform" | "normal"
    a: object  # Q: low or mean
    b: object  # Q: high or sigma

    def draw(self, rng: random.Random) -> float:
        if self.kind == "uniform":
            return rng.uniform(self.a.n, self.b.n)
        return rng.gauss(self.a.n, self.b.n)

    def describe(self) -> str:
        from .evaluator import fmt_quantity

        if self.kind == "uniform":
            return f"uniform({fmt_quantity(self.a)}, {fmt_quantity(self.b)})"
        return f"normal(mean {fmt_quantity(self.a)}, σ {fmt_quantity(self.b)})"


@dataclass
class SweepVal:
    samples: int
    errors: list  # tracking error (m) of each sample
    record: str
    worst_case: str

    def daponte_member(self, name: str):
        from .evaluator import Q

        mm = units.lookup("mm")
        L = units.dim(L=1)
        ordered = sorted(self.errors)
        if name == "samples":
            return Q(float(self.samples), units.DIMLESS)
        if name == "worst":
            return Q(ordered[-1], L, None, mm)
        if name == "mean":
            return Q(sum(ordered) / len(ordered), L, None, mm)
        if name == "p95":
            return Q(ordered[min(len(ordered) - 1, int(math.ceil(0.95 * len(ordered))) - 1)], L, None, mm)
        if name == "sampled":
            return self.record
        return getattr(self, name)


def _register_members() -> None:
    L = T.QType(units.dim(L=1))
    T.OPAQUE_MEMBERS["Sweep"] = {"samples": T.INT, "worst": L, "mean": L, "p95": L, "sampled": T.TEXT,
                                 "worst_case": T.TEXT}


_register_members()


def sweep(path, kp: float, samples: int, seed: int, payload, start_offset, friction, max_torque) -> SweepVal:
    from . import std_sim

    if not 1 <= samples <= 2000:
        raise std_sim.MechError("EVAL_BUDGET_EXCEEDED", f"samples must be between 1 and 2000, found {samples}")
    rng = random.Random(seed)
    errors = []
    worst = (-1.0, "")
    n = len(path.robot.movable)
    for k in range(samples):
        m = max(payload.draw(rng), 0.0) if payload else None
        offs = [start_offset.draw(rng) for _ in range(n)] if start_offset else None
        fr = max(friction.draw(rng), 0.0) if friction else 0.0
        r = std_sim.run(path, kp, max_torque, m, fr, [], 0.8, 0.5, offs)
        errors.append(r.tracking_error)
        if r.tracking_error > worst[0]:
            parts = [f"sample {k + 1}"]
            if m is not None:
                parts.append(f"payload {m * 1000:.4g} g")
            if offs is not None:
                parts.append("start offset " + ", ".join(f"{math.degrees(o):.3g}°" for o in offs))
            if friction:
                parts.append(f"friction {fr:.4g} N·m")
            worst = (r.tracking_error, "; ".join(parts))
    dists = [f"{name} ~ {d.describe()}" for name, d in
             (("payload", payload), ("start offset (each joint)", start_offset), ("joint friction", friction)) if d]
    record = (f"{samples} samples, seed {seed}; " + ("; ".join(dists) if dists else "no randomized inputs")
              + "; draws are independent (no correlations modelled); results hold for these samples only")
    return SweepVal(samples, errors, record, worst[1])


# ------------------------------------------------------------------ checker and evaluator hooks


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    if fn in ("uniform", "normal"):
        first, second = ("low", "high") if fn == "uniform" else ("mean", "sigma")
        (a_arg, at), (b_arg, bt) = bound[first], bound[second]
        if at.dim != bt.dim:  # type: ignore[attr-defined]
            ck.diags.error("TYPE_UNIT_MISMATCH", f"scn.{fn}: both values need the same unit kind, found {at} and {bt}",
                           b_arg.span)
            return T.ERROR
        return T.DistributionType(T.QType(at.dim, at.kind))  # type: ignore[attr-defined]
    want = {"payload": units.dim(M=1), "start_offset": units.DIMLESS, "friction": units.dim(M=1, L=2, T=-2)}
    for key, dim in want.items():
        if key in bound:
            arg, dt = bound[key]
            if dt.elem.dim != dim or (key == "start_offset" and dt.elem.kind != units.ANGLE):  # type: ignore[attr-defined]
                what = {"payload": "a mass", "start_offset": "an angle", "friction": "a torque"}[key]
                ck.diags.error("TYPE_UNIT_MISMATCH", f"'{key}' must be a distribution of {what}, found {dt}", arg.span)
                return T.ERROR
    return T.OpaqueType("Sweep")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail
    from .std_mechanics import MechError

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    if fn == "uniform":
        if a["high"].n < a["low"].n:
            raise _fail("SCENARIO_INVALID", "uniform(low, high) needs low <= high", e.span)
        return DistVal("uniform", a["low"], a["high"])
    if fn == "normal":
        if a["sigma"].n < 0:
            raise _fail("SCENARIO_INVALID", "a normal distribution's sigma cannot be negative", e.span)
        return DistVal("normal", a["mean"], a["sigma"])
    try:
        return sweep(a["path"], a["kp"].n, int(a["samples"].n), int(a["seed"].n), a.get("payload"),
                     a.get("start_offset"), a.get("friction"),
                     [t.n for t in a["max_torque"]] if "max_torque" in a else None)
    except MechError as err:
        raise _fail(err.code, str(err), e.span, notes=err.notes, help=err.help) from None
