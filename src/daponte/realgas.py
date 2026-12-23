"""Real-gas turbojet cycle (roadmap item 127): temperature-dependent properties as Cantera works them out.

Air (N2, O2, Ar, CO2 by mole 0.7809 / 0.2095 / 0.0093 / 0.0004) and its products after burning a kerosene of
formula CH1.917 completely (CO2, H2O, the excess O2, N2, Ar). Properties come from the GRI-Mech 3.0 thermodynamic
data shipped with Cantera (NASA polynomials), held here for the five species and summed as Cantera's IdealGasPhase
sums them, so Cantera need not be installed (the compiler written in Da Ponte does the same, compiler/src/jet.dp,
and the tests compare both against Cantera where it is installed). Compositions are frozen through each component: no dissociation,
which is accurate below about 1700 K. The burner balance uses sensible enthalpies (each state minus its own value
at 298.15 K) with the fuel's lower heating value supplying the chemical energy, so formation enthalpies are not
counted twice. Compression and expansion are isentropic at constant composition, scaled by the component
efficiencies; a convergent nozzle chokes where the expanding flow reaches its local speed of sound.
"""

from __future__ import annotations

import math
from functools import lru_cache

AIR = {"N2": 0.7809, "O2": 0.2095, "AR": 0.0093, "CO2": 0.0004}
H_TO_C = 1.917
M = {"C": 12.011, "H": 1.008, "N2": 28.014, "O2": 31.998, "AR": 39.948, "CO2": 44.009, "H2O": 18.015}


# GRI-Mech 3.0's species for air and its products, in its order: molecular weight, then NASA polynomial
# coefficients a0..a6 below and above 1000 K
SPECIES = ("O2", "H2O", "CO2", "N2", "AR")
WEIGHT = (31.998, 18.015, 44.009, 28.014, 39.95)
LOW = ((3.78245636, -0.00299673416, 9.84730201e-06, -9.68129509e-09, 3.24372837e-12, -1063.94356, 3.65767573),
       (4.19864056, -0.0020364341, 6.52040211e-06, -5.48797062e-09, 1.77197817e-12, -30293.7267, -0.849032208),
       (2.35677352, 0.00898459677, -7.12356269e-06, 2.45919022e-09, -1.43699548e-13, -48371.9697, 9.90105222),
       (3.298677, 0.0014082404, -3.963222e-06, 5.641515e-09, -2.444854e-12, -1020.8999, 3.950372),
       (2.5, 0.0, 0.0, 0.0, 0.0, -745.375, 4.366))
HIGH = ((3.28253784, 0.00148308754, -7.57966669e-07, 2.09470555e-10, -2.16717794e-14, -1088.45772, 5.45323129),
        (3.03399249, 0.00217691804, -1.64072518e-07, -9.7041987e-11, 1.68200992e-14, -30004.2971, 4.9667701),
        (3.85746029, 0.00441437026, -2.21481404e-06, 5.23490188e-10, -4.72084164e-14, -48759.166, 2.27163806),
        (2.92664, 0.0014879768, -5.68476e-07, 1.0097038e-10, -6.753351e-15, -922.7977, 5.980528),
        (2.5, 0.0, 0.0, 0.0, 0.0, -745.375, 4.366))
GAS_CONSTANT = 8314.46261815324


def available() -> bool:
    return True  # the properties are worked out here; Cantera is not needed


def _nasa(k: int, t: float) -> tuple:
    """cp/R, h/RT and s/R of species k at t, as Cantera's NasaPoly1 works them out."""
    a = LOW[k] if t <= 1000.0 else HIGH[k]
    t2 = t * t
    t3 = t2 * t
    t4 = t3 * t
    c1, c2, c3, c4 = a[1] * t, a[2] * t2, a[3] * t3, a[4] * t4
    return (a[0] + c1 + c2 + c3 + c4,
            a[0] + 0.5 * c1 + 1.0 / 3.0 * c2 + 0.25 * c3 + 0.2 * c4 + a[5] * (1.0 / t),
            a[0] * math.log(t) + c1 + 0.5 * c2 + 1.0 / 3.0 * c3 + 0.25 * c4 + a[6])


class _State:
    """A mixture's state as Cantera's IdealGasPhase gives it: mass enthalpy, entropy, cp and cv, mean molecular
    weight (mass fractions normalised as Phase normalises them)."""

    def __init__(self, comp: tuple, t: float, p: float):
        given = dict(comp)
        y = [max(given.get(k, 0.0), 0.0) for k in SPECIES]
        norm = sum(y)
        ym = [y[k] * (1.0 / norm) * (1.0 / WEIGHT[k]) for k in range(5)]
        mmw = 1.0 / sum(ym)
        props = [_nasa(k, t) for k in range(5)]
        cp = h = s = xlogx = 0.0
        for k in range(5):
            cp += ym[k] * props[k][0]
            h += ym[k] * props[k][1]
            s += ym[k] * props[k][2]
            xlogx += ym[k] * math.log(max(ym[k], 1.0e-300))
        cp_mole = GAS_CONSTANT * (mmw * cp)
        self.enthalpy_mass = GAS_CONSTANT * t * (mmw * h) / mmw
        self.entropy_mass = GAS_CONSTANT * (mmw * s - (mmw * xlogx + math.log(mmw)) - math.log(p / 101325.0)) / mmw
        self.cp_mass = cp_mole / mmw
        self.cv_mass = (cp_mole - GAS_CONSTANT) / mmw
        self.mean_molecular_weight = mmw
        self.density_mass = p * mmw / (GAS_CONSTANT * t)


def _air_mass() -> dict:
    tot = sum(x * M[k] for k, x in AIR.items())
    return {k: x * M[k] / tot for k, x in AIR.items()}


@lru_cache(maxsize=256)
def products(far: float) -> tuple:
    """Mass fractions (as a sorted tuple) of the products of 1 kg of air with `far` kg of fuel, burned completely."""
    y = dict(_air_mass())
    unit = M["C"] + H_TO_C * M["H"]  # kg per kmol of CH1.917
    n = far / unit  # kmol of fuel units per kg of air
    y["CO2"] = y.get("CO2", 0.0) + n * M["CO2"]
    y["H2O"] = n * H_TO_C / 2 * M["H2O"]
    y["O2"] = y["O2"] - n * (1 + H_TO_C / 4) * M["O2"]
    if y["O2"] < 0:
        raise ValueError("more fuel than the air can burn (beyond stoichiometric)")
    tot = 1 + far
    return tuple(sorted((k, v / tot) for k, v in y.items()))


AIR_Y = tuple(sorted(_air_mass().items()))


def _set(comp: tuple, t: float, p: float) -> _State:
    return _State(comp, t, p)


def h(comp: tuple, t: float) -> float:
    """Sensible enthalpy, J/kg, relative to the same mixture at 298.15 K."""
    h_t = _set(comp, t, 101325.0).enthalpy_mass
    return h_t - _set(comp, 298.15, 101325.0).enthalpy_mass


def s(comp: tuple, t: float, p: float) -> float:
    return _set(comp, t, p).entropy_mass


def cp(comp: tuple, t: float) -> float:
    return _set(comp, t, 101325.0).cp_mass


def gamma(comp: tuple, t: float) -> float:
    g = _set(comp, t, 101325.0)
    return g.cp_mass / g.cv_mass


def t_from_h(comp: tuple, target: float, lo: float = 150.0, hi: float = 3000.0) -> float:
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if h(comp, mid) < target else (lo, mid)
    return 0.5 * (lo + hi)


def t_isentropic(comp: tuple, t1: float, p1: float, p2: float) -> float:
    s1 = s(comp, t1, p1)
    lo, hi = 100.0, 3500.0
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if s(comp, mid, p2) < s1 else (lo, mid)
    return 0.5 * (lo + hi)


def sound(comp: tuple, t: float) -> float:
    g = _set(comp, t, 101325.0)
    r = 8314.462618 / g.mean_molecular_weight
    return math.sqrt(g.cp_mass / g.cv_mass * r * t)


def run(e, mach: float, altitude: float):
    """The turbojet of `e` (std_jet.TurbojetVal) with real-gas properties: the same stations and outputs."""
    from .std_jet import RunVal, isa

    t0, p0 = isa(altitude)
    a0 = sound(AIR_Y, t0)
    v0 = mach * a0
    h0 = h(AIR_Y, t0)
    # intake: total temperature from the energy balance; total pressure from an isentrope reaching only part of
    # the ram rise (the intake efficiency)
    t02 = t_from_h(AIR_Y, h0 + v0 * v0 / 2)
    t02s = t_from_h(AIR_Y, h0 + e.eta_i * v0 * v0 / 2)
    lo, hi = p0, p0 * 50
    for _ in range(80):  # p02 such that an isentrope from (t0, p0) reaches t02s
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if t_isentropic(AIR_Y, t0, p0, mid) < t02s else (lo, mid)
    p02 = 0.5 * (lo + hi)
    p03 = p02 * e.pr
    t03s = t_isentropic(AIR_Y, t02, p02, p03)
    h02 = h(AIR_Y, t02)
    wc = (h(AIR_Y, t03s) - h02) / e.eta_c
    h03 = h02 + wc
    t03 = t_from_h(AIR_Y, h03)
    # burner: air at t03 plus fuel energy makes products at the turbine inlet temperature
    f = 0.02
    for _ in range(60):
        prod = products(f)
        # (1 + f) h_prod(T4) = h_air(T3) + f eta_b LHV, solved for f; the products depend on f, so iterate
        new = (h(prod, e.tit) - h03) / (e.eta_b * e.lhv - h(prod, e.tit))
        if new <= 0:
            raise ValueError("the turbine inlet temperature is not above the compressor exit: no fuel would be burned")
        if abs(new - f) < 1e-10:
            f = new
            break
        f = new
    prod = products(f)
    p04 = p03 * (1 - e.burner_loss)
    h04 = h(prod, e.tit)
    h05 = h04 - wc / (e.eta_m * (1 + f))
    t05 = t_from_h(prod, h05)
    h05s = h04 - (h04 - h05) / e.eta_t
    t05s = t_from_h(prod, h05s)
    lo, hi = 1.0, p04
    for _ in range(80):  # p05 where the isentrope from (T4, p04) reaches t05s
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if t_isentropic(prod, e.tit, p04, mid) < t05s else (lo, mid)
    p05 = 0.5 * (lo + hi)
    if p05 <= p0:
        raise ValueError(f"after the turbine only {p05 / 1e5:.3g} bar is left, below ambient {p0 / 1e5:.3g} bar: "
                         "no jet thrust")
    mdot_g = e.mass_flow * (1 + f)

    def expand(p):
        """(velocity, static T) after expanding from station 5 to pressure p with the nozzle efficiency."""
        ts = t_isentropic(prod, t05, p05, p)
        dh = e.eta_j * (h05 - h(prod, ts))
        return math.sqrt(max(2 * dh, 0.0)), t_from_h(prod, h05 - dh)

    v_full, t_full = expand(p0)
    choked = e.nozzle == "convergent" and v_full > sound(prod, t_full)
    if choked:
        lo, hi = p0, p05
        for _ in range(60):  # throat pressure where the flow reaches its own speed of sound
            mid = 0.5 * (lo + hi)
            v, t = expand(mid)
            lo, hi = (lo, mid) if v < sound(prod, t) else (mid, hi)
        pc = 0.5 * (lo + hi)
        vj, tc = expand(pc)
        g = _set(prod, tc, pc)
        rho = g.density_mass
        area = mdot_g / (rho * vj)
        thrust = mdot_g * vj - e.mass_flow * v0 + area * (pc - p0)
        t9, p9 = tc, pc
    else:
        vj, t9 = v_full, t_full
        thrust = mdot_g * vj - e.mass_flow * v0
        p9 = p0
    fuel = e.mass_flow * f
    ve = (thrust + e.mass_flow * v0) / mdot_g
    dke = 0.5 * mdot_g * ve * ve - 0.5 * e.mass_flow * v0 * v0
    thermal = dke / (fuel * e.lhv)
    propulsive = thrust * v0 / dke if v0 > 0 else 0.0
    stations = {"2": (t02, p02), "3": (t03, p03), "4": (e.tit, p04), "5": (t05, p05), "9": (t9, p9)}
    return RunVal(stations, thrust, fuel, fuel / thrust if thrust > 0 else math.inf, thrust / e.mass_flow, vj, v0,
                  choked, thermal, propulsive, mach, altitude, wc / (e.eta_m * (1 + f)), e.tit, "",
                  "real gas (Cantera GRI-Mech 3.0 properties, frozen composition, complete combustion of CH1.917, "
                  "no dissociation)")
