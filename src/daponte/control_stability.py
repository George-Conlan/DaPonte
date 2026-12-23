"""Closed-loop stability of a @control controller with its plant (roadmap item 176): `control.stability(...)`.

    export const loop = control.stability(plant: control.inertia(inertia: 0.004 [kg*m^2], damping: 0.02 [N*m*s]),
                                          around: Input(target: 0 deg, measured: 0 deg, age: 0 ms),
                                          measured: "measured", command: "command");

The controller. Its `tick` is any Da Ponte function, so it is linearised where it runs: from its initial state with
the input `around`, each numeric field of the state and the measured value are nudged in turn and the tick
re-run, giving its own state-space model (s' = Ac s + Bc y, u = Cc s + Dc y; y the measured field, u the command
field). The target and every other input stay as `around` gives them.

The plant. `control.inertia(inertia:, damping:)` is a joint driven by torque (J θ'' = u - b θ'), the command a
torque and the measurement an angle; `control.lag(tau:, gain:)` is a servo or drive that follows its command
with a first-order lag (τ y' = k u - y), the command and the measurement alike. Each is discretised exactly (zero-
order hold) at the controller's declared rate: the command is computed from the sample and held for one period.

The verdict. The closed loop is stable when every pole lies inside the unit circle; pass when it is stable and the
loop's gain and phase margins (from its frequency response up to the Nyquist frequency, the loop broken at the
command) meet `min_gain_margin` (a ratio, default 2: 6 dB) and `min_phase_margin` (default 30 deg); fail when it
is unstable or a margin is short; unknown when a pole sits on the unit circle (an integrator with nothing to
settle it), which this test cannot call either way. It is a linear answer about small motions near `around`: a
saturating or switching controller can do worse with large ones.
"""

from __future__ import annotations

import cmath
import math
from dataclasses import dataclass, replace


@dataclass
class PlantVal:
    kind: str  # "inertia" | "lag"
    a: float  # inertia (kg m^2) or tau (s)
    b: float  # damping (N m s) or gain

    def continuous(self):
        """(A, B, C) of the plant in continuous time, SI units."""
        if self.kind == "inertia":
            return [[0.0, 1.0], [0.0, -self.b / self.a]], [[0.0], [1.0 / self.a]], [[1.0, 0.0]]
        return [[-1.0 / self.a]], [[self.b / self.a]], [[1.0]]

    def describe(self) -> str:
        if self.kind == "inertia":
            return f"a joint of inertia {self.a:.4g} kg·m² with damping {self.b:.4g} N·m·s, driven by torque"
        return f"a first-order lag of {self.a * 1000:.4g} ms with gain {self.b:.4g}"

    def daponte_fmt(self):
        return f"Plant({self.describe()})"

    def daponte_key(self):
        return ("plant", self.kind, self.a, self.b)


def _discrete(plant: PlantVal, T: float):
    import numpy as np
    from scipy.linalg import expm

    A, B, C = (np.array(m, dtype=float) for m in plant.continuous())
    n = A.shape[0]
    M = np.zeros((n + 1, n + 1))
    M[:n, :n], M[:n, n:] = A, B
    E = expm(M * T)
    return E[:n, :n], E[:n, n:], C


def linearise(ev, info, around, measured: str, command: str):
    """(Ac, Bc, Cc, Dc, state field names) of the controller's tick at its initial state and `around`."""
    import numpy as np

    from .evaluator import Q, RecordVal
    from .std_control import _invoke

    state0 = ev.const(info.initial)
    names = [p.name for p in info.tick.node.params]
    sfields = [k for k, v in state0.fields.items() if isinstance(v, Q)]
    s0 = [state0.fields[k].n for k in sfields]
    y0 = around.fields[measured].n

    def step(s, y):
        st = RecordVal(state0.decl, {**state0.fields, **{k: replace(state0.fields[k], n=v) for k, v in zip(sfields, s)}})
        x = RecordVal(around.decl, {**around.fields, measured: replace(around.fields[measured], n=y)})
        r = _invoke(ev, info.tick, {names[0]: st, names[1]: x})
        nxt = r.fields["state"]
        return [nxt.fields[k].n for k in sfields], r.fields[command].n

    base_s, base_u = step(s0, y0)
    n = len(sfields)
    Ac, Bc, Cc, Dc = np.zeros((n, n)), np.zeros((n, 1)), np.zeros((1, n)), np.zeros((1, 1))
    for i in range(n + 1):
        h = 1e-6 * max(1.0, abs(s0[i] if i < n else y0))
        s = list(s0)
        y = y0
        if i < n:
            s[i] += h
        else:
            y += h
        ns, u = step(s, y)
        col = [(a - b) / h for a, b in zip(ns, base_s)]
        du = (u - base_u) / h
        if i < n:
            Ac[:, i], Cc[0, i] = col, du
        else:
            Bc[:, 0], Dc[0, 0] = col, du
    return Ac, Bc, Cc, Dc, sfields


def analyse(ev, info, plant: PlantVal, around, measured: str, command: str, min_gm: float, min_pm: float):
    """(status, report)."""
    import numpy as np

    T = 1.0 / info.rate
    Ac, Bc, Cc, Dc, sfields = linearise(ev, info, around, measured, command)
    Ad, Bd, Cp = _discrete(plant, T)
    top = np.hstack([Ad + Bd @ Dc @ Cp, Bd @ Cc])
    bottom = np.hstack([Bc @ Cp, Ac]) if Ac.size else np.zeros((0, top.shape[1]))
    M = np.vstack([top, bottom])
    poles = np.linalg.eigvals(M)
    radius = max(abs(p) for p in poles)

    def loop(w):  # the loop broken at the command: L = -C(z) P(z)
        z = cmath.exp(1j * w * T)
        P = (Cp @ np.linalg.solve(z * np.eye(Ad.shape[0]) - Ad, Bd))[0, 0]
        Cz = Dc[0, 0] + ((Cc @ np.linalg.solve(z * np.eye(Ac.shape[0]) - Ac, Bc))[0, 0] if Ac.size else 0)
        return -Cz * P

    ws = np.logspace(math.log10(1e-3 / T), math.log10(math.pi / T * 0.999), 4000)
    Ls = [loop(w) for w in ws]
    gm, gm_f, pm, pm_f = math.inf, None, math.inf, None
    for k in range(1, len(ws)):
        a, b = Ls[k - 1], Ls[k]
        if (a.imag > 0) != (b.imag > 0) and min(a.real, b.real) < 0:  # the phase crosses -180 deg
            t = a.imag / (a.imag - b.imag)
            L = a + t * (b - a)
            if abs(L) > 0 and 1 / abs(L) < gm:
                gm, gm_f = 1 / abs(L), ws[k] / (2 * math.pi)
        if (abs(a) - 1) * (abs(b) - 1) <= 0 and abs(a) != abs(b):  # the gain crosses 1
            t = (abs(a) - 1) / (abs(a) - abs(b))
            L = a + t * (b - a)
            margin = 180 + math.degrees(cmath.phase(L))
            margin = (margin + 180) % 360 - 180
            if abs(margin) < abs(pm):
                pm, pm_f = margin, ws[k] / (2 * math.pi)
    settle = (-T / math.log(radius)) if 0 < radius < 1 else None
    head = (f"{info.module} at {info.rate:g} Hz with {plant.describe()}, linearised at its initial state "
            f"({', '.join(sfields) or 'no state'}) and {measured} = {around.fields[measured].n:g}: ")
    lines = []
    if abs(radius - 1) < 1e-6:
        status = "unknown"
        lines.append(head + f"a closed-loop pole lies on the unit circle (|z| = {radius:.6f}): marginal, neither "
                     "settling nor growing in the linear model")
    elif radius > 1:
        status = "fail"
        lines.append(head + f"unstable: the largest closed-loop pole is |z| = {radius:.4f}, outside the unit circle, "
                     "so a small error grows")
    else:
        status = "pass"
        lines.append(head + f"stable: the largest closed-loop pole is |z| = {radius:.4f} (errors shrink with a time "
                     f"constant of {settle * 1000:.3g} ms)")
    gm_text = "infinite (the phase never reaches -180°)" if gm == math.inf else \
        f"{gm:.3g} ({20 * math.log10(gm):.3g} dB) at {gm_f:.3g} Hz"
    pm_text = "not defined (the loop gain never crosses 1)" if pm == math.inf else f"{pm:.3g}° at {pm_f:.3g} Hz"
    lines.append(f"  gain margin {gm_text}, needed {min_gm:g}")
    lines.append(f"  phase margin {pm_text}, needed {min_pm:g}°")
    if status == "pass" and (gm < min_gm or (pm != math.inf and pm < min_pm)):
        status = "fail"
        lines.append("  stable, but with less margin than required: plant changes (a heavier payload, a slower "
                     "servo) could make it oscillate")
    lines.append("  (a linear answer for small motions near the operating point)")
    return status, "\n".join(lines), radius, (gm, pm)


__all__ = ["PlantVal", "linearise", "analyse"]
