"""Hot-section life (roadmap item 98): creep rupture by the Larson-Miller parameter and low-cycle fatigue by
Manson's universal slopes.

Larson-Miller: P = T (C + log10 t_r), with T in kelvin, t_r in hours and C = 20. Each alloy carries a curve of
rupture stress against P; Da Ponte interpolates log(stress) linearly in P. The curves are approximate typical values
read from published rupture data and are labelled so; a real design uses the supplier's certified curves (pass
your own with `fea.creep(..., curve:)`).

Universal slopes (Manson 1965): total strain range
    d_eps = 3.5 (S_u / E) N^-0.12 + D^0.6 N^-0.6,   D = ln(1 / (1 - RA))
needs only the ultimate strength, Young's modulus and the reduction in area RA. A start-stop cycle from rest to
the running stress and back gives the strain range sigma_max / E (elastic; plasticity at notches is not
modelled, so a local yield is reported, not hidden).
"""

from __future__ import annotations

import math

C_LM = 20.0

# alloy: (Larson-Miller curve [(P, rupture stress MPa)], reduction in area, highest sensible metal temperature K,
#         description)
ALLOYS: dict[str, tuple[list, float, float, str]] = {
    "inconel-718": ([(20000, 900), (21200, 700), (22400, 450), (23700, 200), (25000, 70)], 0.30, 973.0,
                    "Inconel 718, solution treated and aged"),
    "ti-6al-4v": ([(15000, 600), (16500, 400), (17800, 200), (19000, 90)], 0.35, 673.0,
                  "Ti-6Al-4V, annealed"),
}
SOURCE = ("approximate typical Larson-Miller curves (C = 20) read from published rupture data; replace with the "
          "supplier's certified curve for a real design")


def rupture_hours(curve: list, stress_mpa: float, temp_k: float) -> float:
    """Hours to creep rupture at a stress and metal temperature; inf below the curve's weakest point
    is not claimed: stresses below the lowest tabulated value extrapolate the last segment."""
    pts = sorted(curve)
    ls = math.log(stress_mpa)
    # P as a function of log(stress): stress falls as P rises
    if ls >= math.log(pts[0][1]):
        (p0, s0), (p1, s1) = pts[0], pts[1]
    elif ls <= math.log(pts[-1][1]):
        (p0, s0), (p1, s1) = pts[-2], pts[-1]
    else:
        k = next(i for i in range(len(pts) - 1) if math.log(pts[i + 1][1]) <= ls <= math.log(pts[i][1]))
        (p0, s0), (p1, s1) = pts[k], pts[k + 1]
    p = p0 + (p1 - p0) * (ls - math.log(s0)) / (math.log(s1) - math.log(s0))
    return 10 ** (p / temp_k - C_LM)


def lcf_cycles(strain_range: float, ultimate: float, stiffness: float, reduction_in_area: float) -> float:
    """Cycles to crack initiation for a total strain range, by Manson's universal slopes."""
    d = math.log(1 / (1 - reduction_in_area))

    def total(n):
        return 3.5 * ultimate / stiffness * n ** -0.12 + d ** 0.6 * n ** -0.6

    if strain_range >= total(1.0):
        return 1.0
    lo, hi = 0.0, 20.0  # log10 cycles
    if strain_range <= total(10 ** hi):
        return math.inf
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if total(10 ** mid) > strain_range:
            lo = mid
        else:
            hi = mid
    return 10 ** (0.5 * (lo + hi))
