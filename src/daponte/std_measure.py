"""std.measure: calibration fits and inspection with decision rules (spec 9.8; roadmap item 57).

Inside an `@measure` module:

    import std.measure as meas;
    export const cal = meas.fit_offsets(m.arm, data: "runs/cal.csv", joints: ["shoulder", "elbow"]);
    export const calibrated = meas.apply(m.arm, cal);
    export const bore_ok = meas.inspect(parts.p.features.bore, dimension: "diameter",
                                        measured: measured(8.03 mm ± 0.004 mm, source: "bore gauge"),
                                        rule: "guard_band");

Calibration is offline fitting from a saved dataset (no live device): a CSV with `q_<joint>_rad` columns
and the measured tool position `x_m, y_m, z_m`. It fits each listed joint's zero offset by Gauss-Newton on
the forward kinematics, refuses parameters the data cannot tell apart (MEASURE_NOT_IDENTIFIABLE), and gives
each offset a ±2σ band from the residuals. Fitted values carry `fitted` provenance.

Inspection compares a measurement against the feature's specified tolerance. The measurement's own
uncertainty stays separate from the manufacturing tolerance, and the decision rule is explicit:
"guard_band" passes only when the whole uncertainty band is inside the specification and fails only
when it is wholly outside (otherwise unknown); "simple" accepts any measured value inside the
specification and says that it ignores the measurement uncertainty.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from . import typesys as T
from . import units

SIGNATURES: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "fit_offsets": (("robot", "robot", True), ("data", "text_literal", True), ("joints", "textlist", True)),
    "apply": (("robot", "robot", True), ("calibration", "calibration", True)),
    "inspect": (("feature", "feature", True), ("dimension", "text_literal", True), ("measured", "length", True),
                ("rule", "decision_rule", True)),
}


@dataclass
class CalibrationVal:
    names: list  # joints fitted
    offsets: list  # Q angles with ±2σ bands
    rms: float  # m, residual after the fit
    samples: int
    source: str

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "offsets":
            return self.offsets
        if name == "rms":
            return Q(self.rms, units.dim(L=1), None, units.lookup("mm"))
        if name == "samples":
            return Q(float(self.samples), units.DIMLESS)
        if name == "report":
            return (f"fitted zero offsets for {', '.join(self.names)} from {self.samples} poses in {self.source}; "
                    f"RMS residual {self.rms * 1000:.3g} mm")
        raise AttributeError(name)


def _register_members() -> None:
    T.OPAQUE_MEMBERS["Calibration"] = {"offsets": T.ArrayType(T.QType(units.DIMLESS, units.ANGLE, True)),
                                       "rms": T.QType(units.dim(L=1)), "samples": T.INT, "report": T.TEXT}


_register_members()


def _read(path, names: list[str]):
    from .std_mechanics import MechError

    header, rows = None, []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        cells = [c.strip() for c in line.split(",")]
        if header is None:
            header = cells
        else:
            rows.append(cells)
    need = [f"q_{n}_rad" for n in names] + ["x_m", "y_m", "z_m"]
    missing = [c for c in need if header is None or c not in header]
    if missing:
        raise MechError("REPLAY_STREAM_MISSING", f"{path.name} has no column(s) {', '.join(missing)}",
                        help="a calibration dataset needs every joint's value and the measured tool x_m, y_m, z_m")
    idx = [header.index(c) for c in need]
    data = []
    for k, r in enumerate(rows):
        try:
            vals = [float(r[i]) for i in idx]
        except (ValueError, IndexError):
            raise MechError("REPLAY_INVALID", f"{path.name}, data row {k + 1}: not a number where one is expected")
        data.append((vals[:len(names)], tuple(vals[len(names):])))
    return data


def fit_offsets(robot, path, fit: list[str]) -> CalibrationVal:
    from .evaluator import Q
    from .std_dynamics import _solve, _sym_eigen
    from .std_mechanics import MechError, fk_float

    names = robot.names
    unknown = [n for n in fit if n not in names]
    if unknown:
        raise MechError("MEMBER_UNDEFINED", f"this robot has no joint named {', '.join(unknown)}")
    data = _read(path, names)
    idx = [names.index(n) for n in fit]
    m, n = 3 * len(data), len(fit)
    if m <= n:
        raise MechError("MEASURE_NOT_IDENTIFIABLE", f"{len(data)} pose(s) cannot determine {n} offset(s)")

    def residuals(p):
        out = []
        for q, x in data:
            qq = list(q)
            for k, i in enumerate(idx):
                qq[i] += p[k]
            out += [a - b for a, b in zip(fk_float(robot, qq), x)]
        return out

    p = [0.0] * n
    jtj = None
    for _ in range(30):
        r0 = residuals(p)
        jac = []
        for k in range(n):
            pk = list(p)
            pk[k] += 1e-7
            jac.append([(a - b) / 1e-7 for a, b in zip(residuals(pk), r0)])  # column k
        jtj = [[sum(jac[a][i] * jac[b][i] for i in range(m)) for b in range(n)] for a in range(n)]
        ev = _sym_eigen(jtj)
        if ev[0] <= 1e-9 * max(ev[-1], 1e-300):
            best = (-1.0, 0, 1)  # the pair of parameters whose effects on the tool are most alike
            for a in range(n):
                for b in range(a + 1, n):
                    na = math.sqrt(sum(x * x for x in jac[a])) or 1e-300
                    nb = math.sqrt(sum(x * x for x in jac[b])) or 1e-300
                    c = abs(sum(x * y for x, y in zip(jac[a], jac[b]))) / (na * nb)
                    best = max(best, (c, a, b))
            what = (f"{fit[best[1]]} and {fit[best[2]]} move the tool the same way in these poses" if n > 1 else
                    f"{fit[0]} does not move the tool in these poses")
            raise MechError("MEASURE_NOT_IDENTIFIABLE", f"the data cannot tell the offsets apart: {what}",
                            help="add poses where those joints move the tool differently, or fit fewer offsets")
        g = [sum(jac[k][i] * r0[i] for i in range(m)) for k in range(n)]
        step = _solve(jtj, [-x for x in g])
        p = [a + b for a, b in zip(p, step)]
        if max(abs(s) for s in step) < 1e-12:
            break
    r = residuals(p)
    ssr = sum(x * x for x in r)
    sigma2 = ssr / (m - n)
    inv = [[col[i] for col in (_solve(jtj, [1.0 if rr == j else 0.0 for rr in range(n)]) for j in range(n))]
           for i in range(n)]
    offsets = []
    for k in range(n):
        band = 2 * math.sqrt(max(sigma2 * inv[k][k], 0.0))
        c = {f"fit {fit[k]} offset (2σ)": (-band, band)} if band > 0 else {}
        offsets.append(Q(p[k], units.DIMLESS, units.ANGLE, units.lookup("deg"), c,
                         (p[k] - band, p[k] + band) if band > 0 else None))
    return CalibrationVal(list(fit), offsets, math.sqrt(ssr / len(data)), len(data), path.name)


def apply(robot, cal: CalibrationVal):
    joints = []
    for j in robot.joints:
        if j.name in cal.names:
            j = replace(j, zero=j.zero + cal.offsets[cal.names.index(j.name)].n)
        joints.append(j)
    return replace(robot, joints=joints)


def inspect(feature, dimension: str, measured, rule: str):
    from . import tolerance as tol
    from .std_test import TestVal

    spec = getattr(feature, dimension)
    if spec is None or not spec.c:
        raise ValueError(f"the {dimension} of '{feature.name}' has no tolerance in the design, so there is "
                         "nothing to inspect against")
    r = tol.analyze(spec.n, spec.c)
    lo, hi = spec.n + r.wc_lower, spec.n + r.wc_upper
    m = measured.n
    if measured.c:
        u = tol.analyze(m, measured.c)
        ulo, uhi = m + u.wc_lower, m + u.wc_upper
    else:
        ulo = uhi = m

    def mm(x):
        return f"{x * 1000:.4g} mm"

    spec_t = f"specified {mm(lo)} to {mm(hi)}"
    meas_t = f"measured {mm(m)} (uncertainty {mm(ulo)} to {mm(uhi)})"
    if rule == "simple":
        ok = lo <= m <= hi
        return TestVal("pass" if ok else "fail",
                       f"{feature.name} {dimension}: {meas_t}, {spec_t}: {'inside' if ok else 'outside'} "
                       "(simple acceptance: the measurement uncertainty is not taken into account)")
    if lo <= ulo and uhi <= hi:
        return TestVal("pass", f"{feature.name} {dimension}: {meas_t}, {spec_t}: conforms with the whole "
                       "uncertainty band inside (guard band)")
    if uhi < lo or ulo > hi:
        return TestVal("fail", f"{feature.name} {dimension}: {meas_t}, {spec_t}: does not conform, the whole "
                       "uncertainty band is outside (guard band)")
    return TestVal("unknown", f"{feature.name} {dimension}: {meas_t}, {spec_t}: the uncertainty band straddles "
                   "the limit, so conformance cannot be decided (guard band); measure more precisely")


# ------------------------------------------------------------------ checker and evaluator hooks


def ret_type(ck, fn: str, bound: dict, e) -> T.Type:
    from .std_cad import FEATURE_DIMENSIONS
    from .std_replay import resolve

    if fn == "fit_offsets":
        p = resolve(ck, e, bound["data"][0].value.value)
        if p is None:
            return T.ERROR
        owner = getattr(ck, "std_owner", None)
        if owner is not None:
            ck.file_inputs.setdefault(owner, set()).add(str(p))
            ck.provenance.setdefault(owner, []).append(("fitted", f"joint offsets fitted to {p.name}", e.span))
        ck.replay_files[id(e)] = p
        return T.OpaqueType("Calibration")
    if fn == "apply":
        return bound["robot"][1]
    f_t = bound["feature"][1]
    dim = bound["dimension"][0].value.value
    sizes = [d for d in FEATURE_DIMENSIONS.get(f_t.kind or "bore", ()) if d not in ("x", "y")]  # type: ignore[attr-defined]
    if dim not in sizes:
        ck.diags.error("MEMBER_UNDEFINED", f"inspect: a {f_t.kind or 'bore'} has the sizes {', '.join(sizes)}; "  # type: ignore[attr-defined]
                       f"not '{dim}'", bound["dimension"][0].span)
        return T.ERROR
    return T.OpaqueType("TestResult")


def call(ev, fn: str, e, env, owner):
    from .evaluator import _fail
    from .std_mechanics import MechError

    a = ev._bind_std(SIGNATURES[fn], e, env, owner)
    try:
        if fn == "fit_offsets":
            if any(j.kind != "revolute" for j in a["robot"].movable):
                raise MechError("TYPE_NOT_YET_SUPPORTED", "fit_offsets supports revolute joints in this version")
            return fit_offsets(a["robot"], ev.ck.replay_files[id(e)], list(a["joints"]))
        if fn == "apply":
            return apply(a["robot"], a["calibration"])
        return inspect(a["feature"], a["dimension"], a["measured"], a["rule"])
    except MechError as err:
        raise _fail(err.code, str(err), e.span, notes=err.notes, help=err.help) from None
    except ValueError as err:
        raise _fail("INSPECTION_NO_TOLERANCE", str(err), e.span,
                    help="give the feature a toleranced size in the design, e.g. diameter: 8 mm ± 0.02 mm") from None
