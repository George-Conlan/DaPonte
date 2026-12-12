"""The high-voltage system of an electric vehicle (roadmap item 106): inverter and DC-DC losses, cables sized by
temperature and voltage drop, fuses, contactors and precharge.

Inverter (three-phase, six switches, sinusoidal PWM), per Mohan/Undeland/Robbins and device application notes:
- conduction: a MOSFET switch (SiC) carries the phase current half the time: 6 x R_on x I_rms^2 / 2 for the
  bridge; an IGBT bridge uses V_ce0 and r_ce with the standard modulation-dependent averages.
- switching: per switch f_sw x E_sw scaled linearly with DC voltage and with the average current I_peak / pi.
DC-DC: a stated efficiency at rated power with a fixed no-load loss share (half the losses fixed, half
proportional to load squared, so efficiency falls at light load).

Cables: copper or aluminium, resistance rising with temperature (alpha 0.00393 / 0.00403 per K). Steady
conductor temperature from I^2 R per metre through the insulation's conduction resistance and the surface's
combined convection and radiation (h = 12 W/(m^2 K), free air) to ambient; the insulation thickness grows with
size as in typical automotive HV cable. The smallest standard size that stays within its insulation's rating and
the voltage-drop limit is chosen. Bundles, enclosed conduits and transient (short-time) ratings are not modelled.

Protection: a fuse must carry the continuous current with margin (1.25x) and still protect the cable (its rating
at most the cable's ampacity); a contactor must be rated for the pack's highest voltage and the current; the
precharge resistor must charge the DC-link capacitance to 95% (3 R C) within the stated time and absorb
1/2 C V^2 each time without exceeding its pulse energy.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

CONDUCTORS = {"copper": (1.724e-8, 0.00393), "aluminium": (2.82e-8, 0.00403)}
SIZES_MM2 = (0.5, 0.75, 1.0, 1.5, 2.5, 4, 6, 10, 16, 25, 35, 50, 70, 95, 120, 150, 185, 240)
H_AIR = 12.0
K_INSULATION = 0.29  # XLPE


def insulation_thickness(area_mm2: float) -> float:
    """m, typical automotive HV single-core cable."""
    return 0.0008 if area_mm2 <= 10 else 0.0012 if area_mm2 <= 50 else 0.0016


@dataclass(frozen=True)
class Cable:
    area: float  # m^2
    length: float  # m (one way; the circuit uses two conductors)
    material: str
    max_temp: float  # K, insulation rating

    def resistance_per_m(self, temp: float) -> float:
        rho, alpha = CONDUCTORS[self.material]
        return rho * (1 + alpha * (temp - 293.15)) / self.area

    def thermal_resistance(self) -> float:
        """K m / W from conductor to ambient."""
        d = math.sqrt(4 * self.area / math.pi)
        outer = d + 2 * insulation_thickness(self.area * 1e6)
        return math.log(outer / d) / (2 * math.pi * K_INSULATION) + 1 / (math.pi * outer * H_AIR)

    def temperature(self, current: float, ambient: float) -> float:
        t = ambient
        for _ in range(200):
            new = ambient + current * current * self.resistance_per_m(t) * self.thermal_resistance()
            if new > 2000:
                return math.inf  # thermal runaway of the resistance: far beyond any rating
            if abs(new - t) < 1e-9:
                break
            t = new
        return t

    def ampacity(self, ambient: float) -> float:
        rth, r = self.thermal_resistance(), self.resistance_per_m(self.max_temp)
        return math.sqrt((self.max_temp - ambient) / (rth * r)) if self.max_temp > ambient else 0.0

    def drop(self, current: float, ambient: float) -> float:
        """Volts lost over the go-and-return run at the steady temperature."""
        return current * 2 * self.length * self.resistance_per_m(self.temperature(current, ambient))


def size_cable(current: float, length: float, material: str, max_temp: float, ambient: float, voltage: float,
               max_drop: float) -> Cable | None:
    for a in SIZES_MM2:
        c = Cable(a * 1e-6, length, material, max_temp)
        if c.temperature(current, ambient) <= max_temp and c.drop(current, ambient) <= max_drop * voltage:
            return c
    return None


@dataclass(frozen=True)
class Inverter:
    name: str
    device: str  # "mosfet" | "igbt"
    r_on: float  # ohm (MOSFET R_ds,on or IGBT r_ce)
    v0: float  # V (IGBT V_ce0; 0 for a MOSFET)
    e_sw: float  # J per switching event pair (on + off) at the reference
    v_ref: float
    i_ref: float
    f_sw: float
    max_current: float  # A peak phase
    v_device: float

    def losses(self, i_rms: float, v_dc: float, m: float = 0.9, pf: float = 0.9) -> tuple[float, float]:
        """(conduction W, switching W) for the whole bridge at a phase current and DC voltage."""
        ipk = math.sqrt(2) * i_rms
        if self.device == "mosfet":
            cond = 6 * self.r_on * i_rms * i_rms / 2
        else:  # each of the six positions: an IGBT and its antiparallel diode (diode given the IGBT's values,
            # a stated simplification); with V_ce0 = 0 this reduces to the MOSFET bridge's 3 r I_rms^2
            igbt = (1 / (2 * math.pi) + m * pf / 8) * self.v0 * ipk + (1 / 8 + m * pf / (3 * math.pi)) * self.r_on * ipk ** 2
            diode = (1 / (2 * math.pi) - m * pf / 8) * self.v0 * ipk + (1 / 8 - m * pf / (3 * math.pi)) * self.r_on * ipk ** 2
            cond = 6 * (igbt + diode)
        sw = 6 * self.f_sw * self.e_sw * (v_dc / self.v_ref) * (ipk / math.pi / self.i_ref)
        return cond, sw

    def efficiency(self, power: float, v_dc: float, pf: float = 0.9, m: float = 0.9) -> tuple[float, float]:
        """(efficiency, phase rms current) delivering `power` W to the motor."""
        v_phase_rms = m * v_dc / (2 * math.sqrt(2))
        i_rms = power / (3 * v_phase_rms * pf)
        c, s = self.losses(i_rms, v_dc, m, pf)
        return power / (power + c + s), i_rms


def dcdc_efficiency(power: float, rated: float, eta_rated: float) -> float:
    loss_rated = rated * (1 / eta_rated - 1)
    loss = 0.5 * loss_rated + 0.5 * loss_rated * (power / rated) ** 2
    return power / (power + loss) if power > 0 else 0.0
