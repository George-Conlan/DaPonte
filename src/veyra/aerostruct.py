"""Aircraft structural loads (roadmap item 110): the V-n diagram and spanwise wing loads.

V-n (14 CFR 23 style): the manoeuvre envelope from the stall line n = q S CLmax / W up to the limit load factors,
and gust lines n = 1 +/- Kg rho0 U V a / (2 W/S) with the alleviation factor Kg = 0.88 mu / (5.3 + mu),
mu = 2 (W/S) / (rho c a g), at U = 15.24 m/s (50 ft/s) up to the cruise speed and 7.62 m/s (25 ft/s) at the dive
speed, speeds equivalent at sea level. The design load factor is the larger of the manoeuvre and gust values.

Wing loads: the vortex lattice's spanwise lift shape at the angle that makes the needed lift, scaled so the main
wing carries n x weight (the tail's share is neglected, which is conservative for a conventional tail), then
integrated from the tip inward for shear and bending moment along the right half-span. Inertia relief from the
wing's own weight and from fuel is not subtracted (conservative).
"""

from __future__ import annotations

import math

import numpy as np

G = 9.80665
RHO0 = 1.225


def vn(mass, area, mac, cla, cl_max, cl_neg, n_pos, n_neg, v_c, v_d):
    w = mass * G
    ws = w / area
    mu = 2 * ws / (RHO0 * mac * cla * G)
    kg = 0.88 * mu / (5.3 + mu)

    def gust(u, v):
        return kg * RHO0 * u * v * cla / (2 * ws)
    v_s = math.sqrt(2 * w / (RHO0 * area * cl_max))
    v_a = v_s * math.sqrt(n_pos)
    out = {
        "v_stall": v_s, "v_maneuver": v_a, "kg": kg,
        "gust_c": (1 + gust(15.24, v_c), 1 - gust(15.24, v_c)),
        "gust_d": (1 + gust(7.62, v_d), 1 - gust(7.62, v_d)),
        "n_pos": n_pos, "n_neg": n_neg, "v_c": v_c, "v_d": v_d,
    }
    out["design_pos"] = max(n_pos, out["gust_c"][0], out["gust_d"][0])
    out["design_neg"] = min(n_neg, out["gust_c"][1], out["gust_d"][1])
    return out


def wing_loads(aircraft, load_factor: float, speed: float, rho: float):
    """[(y m, shear N, bending N m)] from root to tip of the right wing half, and the strips' (y, lift per m)."""
    from . import vlm
    from .std_aircraft import _lattice

    ref = aircraft.ref
    lat = _lattice(aircraft.surfaces)
    cl_need = load_factor * aircraft.mass * G / (0.5 * rho * speed * speed * ref.area)
    r1 = vlm.forces(lat, math.radians(2), ref.area, ref.mac, aircraft.cg)
    r2 = vlm.forces(lat, math.radians(6), ref.area, ref.mac, aircraft.cg)
    alpha = math.radians(2) + (cl_need - r1["cl"]) / (r2["cl"] - r1["cl"]) * math.radians(4)
    gamma, _ = lat.solve(alpha)
    strips: dict = {}
    for (a, b), (s, key, chord, span_v), g in zip(lat.bound, lat.strip, gamma):
        if s != ref or key[1] != 1:
            continue
        y = 0.5 * (a[1] + b[1])
        width = abs(b[1] - a[1])
        if key not in strips:
            strips[key] = [y, width, 0.0]
        strips[key][2] += g
    rows = sorted(strips.values())
    total_half = sum(gam * wdt for _, wdt, gam in rows)
    scale = load_factor * aircraft.mass * G / 2 / total_half  # lift per (gamma x width) on the right half
    lift = [(y, w, gam * w * scale) for y, w, gam in rows]  # strip forces, N
    out = []
    for i, (y0, w0, _) in enumerate(lift):
        edge = y0 - w0 / 2
        shear = sum(f for y, w, f in lift[i:])
        moment = sum(f * (y - edge) for y, w, f in lift[i:])
        out.append((edge, shear, moment))
    return out, [(y, f / w) for y, w, f in lift]
