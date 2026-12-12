"""Stability, control and performance (roadmap item 109).

Static stability from the vortex lattice: the neutral point is where the pitching moment no longer changes with
lift, x_np = x_ref - (dCm/dCL) c, and the static margin is (x_np - x_cg) / c (positive is stable). Trim uses an
all-moving tailplane (the second horizontal surface): angle of attack and tail incidence are solved together so
lift equals weight and the moment about the CG vanishes.

Dynamic modes use the standard literal approximations (Nelson, "Flight Stability and Automatic Control", ch. 4-5):
- phugoid: omega = sqrt(2) g / V, damping 1 / (sqrt(2) L/D) (Lanchester);
- short period: omega^2 = Z_a M_q / V - M_a, 2 zeta omega = -(M_q + Z_a / V), with the tail's pitch damping
  C_mq = -2 a_t V_H l_t / c (tail volume V_H = S_t l_t / (S c));
- Dutch roll: omega^2 = (Y_b N_r - N_b Y_r + V N_b) / V with Y_r neglected, using C_n_beta and C_Y_beta from the
  lattice in sideslip and the fin's yaw damping C_nr = -2 a_v V_v l_v / b.
Moments of inertia are inputs. Stick-fixed, rigid, no propulsion effects on stability.

Performance (Anderson, "Aircraft Performance and Design"): stall speed from a stated maximum lift coefficient;
best range speed at the minimum drag; climb from excess power; ground roll s = 1.44 W^2 / (g rho S CLmax T);
range by Breguet (propeller: eta/c (L/D) ln(W0/W1); electric: E eta (L/D) / W).
"""

from __future__ import annotations

import math

import numpy as np

from . import vlm

G = 9.80665


def coeffs(aircraft, alpha: float, beta: float = 0.0, surfaces=None) -> dict:
    surfaces = surfaces or aircraft.surfaces
    ref = surfaces[0]
    from .std_aircraft import _lattice

    r = vlm.forces(_lattice(tuple(surfaces)), alpha, ref.area, ref.mac, aircraft.cg, beta)
    q_s = 0.5 * ref.area
    m = r["moment"]
    r["cn"] = -m[2] / (q_s * ref.span)  # standard yaw: nose right positive (body z is up here)
    r["cy"] = r["force"][1] / q_s
    return r


def neutral_point(aircraft) -> tuple[float, float, float]:
    """(x_np m, static margin, dCm/dalpha per rad)."""
    a1, a2 = math.radians(1), math.radians(4)
    r1, r2 = coeffs(aircraft, a1), coeffs(aircraft, a2)
    dcl, dcm = r2["cl"] - r1["cl"], r2["cm"] - r1["cm"]
    c = aircraft.ref.mac
    x_np = aircraft.cg[0] - dcm / dcl * c
    return x_np, (x_np - aircraft.cg[0]) / c, dcm / (a2 - a1)


def _with_tail(aircraft, delta: float):
    from dataclasses import replace

    out = list(aircraft.surfaces)
    k = next(i for i, s in enumerate(out) if i > 0 and not s.vertical)
    out[k] = replace(out[k], incidence=out[k].incidence + delta)
    return tuple(out)


def trim(aircraft, speed: float, rho: float) -> tuple[float, float, dict] | None:
    """(alpha, tail incidence change, coefficients) for level flight at a speed, or None when it cannot trim."""
    if not any(i > 0 and not s.vertical for i, s in enumerate(aircraft.surfaces)):
        return None
    cl_need = aircraft.mass * G / (0.5 * rho * speed * speed * aircraft.ref.area)
    x = np.array([math.radians(3), 0.0])
    for _ in range(30):
        def f(v):
            r = coeffs(aircraft, v[0], 0.0, _with_tail(aircraft, v[1]))
            return np.array([r["cl"] - cl_need, r["cm"]]), r
        f0, r0 = f(x)
        if np.max(np.abs(f0)) < 1e-9:
            return float(x[0]), float(x[1]), r0
        J = np.zeros((2, 2))
        for k in range(2):
            dx = np.zeros(2)
            dx[k] = 1e-4
            J[:, k] = (f(x + dx)[0] - f0) / 1e-4
        try:
            x = x - np.linalg.solve(J, f0)
        except np.linalg.LinAlgError:
            return None
        if abs(x[0]) > math.radians(20) or abs(x[1]) > math.radians(30):
            return None
    return None


def tail_terms(aircraft):
    """(tail volume, tail arm m, tail lift slope per rad) of the horizontal tail, or None."""
    ref = aircraft.ref
    tail = next((s for i, s in enumerate(aircraft.surfaces) if i > 0 and not s.vertical), None)
    if tail is None:
        return None
    arm = (tail.at[0] + 0.25 * tail.mac) - (ref.at[0] + 0.25 * ref.mac)
    ar = tail.span ** 2 / tail.area
    a_t = 2 * math.pi * ar / (2 + math.sqrt(ar * ar + 4))
    return tail.area * arm / (ref.area * ref.mac), arm, a_t


def fin_terms(aircraft):
    ref = aircraft.ref
    fin = next((s for s in aircraft.surfaces if s.vertical), None)
    if fin is None:
        return None
    arm = (fin.at[0] + 0.25 * fin.mac) - (ref.at[0] + 0.25 * ref.mac)
    ar = 2 * fin.span ** 2 / (2 * fin.area)  # the fuselage and tail act as an end plate: effective AR doubles
    a_v = 2 * math.pi * ar / (2 + math.sqrt(ar * ar + 4))
    return fin.area * arm / (ref.area * ref.span), arm, a_v


def modes(aircraft, speed: float, rho: float, inertia: tuple, l_over_d: float) -> dict:
    ref = aircraft.ref
    m, s, c, b = aircraft.mass, ref.area, ref.mac, ref.span
    ixx, iyy, izz = inertia
    q = 0.5 * rho * speed * speed
    out = {"phugoid_hz": math.sqrt(2) * G / speed / (2 * math.pi), "phugoid_damping": 1 / (math.sqrt(2) * l_over_d)}
    r1, r2 = coeffs(aircraft, math.radians(1)), coeffs(aircraft, math.radians(3))
    cla = (r2["cl"] - r1["cl"]) / math.radians(2)
    cma = (r2["cm"] - r1["cm"]) / math.radians(2)
    tt = tail_terms(aircraft)
    cmq = -2 * tt[2] * tt[0] * tt[1] / c if tt else 0.0
    za = -q * s * cla / m
    ma = q * s * c * cma / iyy
    mq = q * s * c * c * cmq / (2 * speed * iyy)
    w2 = za * mq / speed - ma
    if w2 > 0:
        w = math.sqrt(w2)
        out["short_period_hz"], out["short_period_damping"] = w / (2 * math.pi), -(mq + za / speed) / (2 * w)
    else:
        out["short_period_hz"], out["short_period_damping"] = 0.0, -1.0
    ft = fin_terms(aircraft)
    if ft:
        rb = coeffs(aircraft, math.radians(2), math.radians(4))
        r0 = coeffs(aircraft, math.radians(2), 0.0)
        cnb = (rb["cn"] - r0["cn"]) / math.radians(4)
        cyb = (rb["cy"] - r0["cy"]) / math.radians(4)
        cnr = -2 * ft[2] * ft[0] * ft[1] / b
        nb = q * s * b * cnb / izz
        nr = q * s * b * b * cnr / (2 * speed * izz)
        yb = q * s * cyb / m
        w2 = (yb * nr + speed * nb) / speed
        out["cn_beta"] = cnb
        if w2 > 0:
            w = math.sqrt(w2)
            out["dutch_roll_hz"], out["dutch_roll_damping"] = w / (2 * math.pi), -(yb / speed + nr) / (2 * w)
        else:
            out["dutch_roll_hz"], out["dutch_roll_damping"] = 0.0, -1.0
    return out
