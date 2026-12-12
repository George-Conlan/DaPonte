"""Vehicle dynamics (roadmap item 101): tyres, straight-line performance, handling and ride.

Tyres follow Pacejka's magic formula, F = D sin(C atan(B x - E (B x - atan(B x)))) with D = mu Fz. The
coefficients are stated: typical dry asphalt values by default (Pacejka, "Tyre and Vehicle Dynamics", ch. 4).
Cornering stiffness grows less than in proportion to load (it peaks at a rated load); that load sensitivity is
what makes a nose-heavy car understeer.
- Straight line: power-limited, traction-limited and force-limited acceleration with load transfer, aerodynamic
  drag and rolling resistance, integrated in time (RK4). Top speed is where drive force meets road load. Braking
  uses an ideal brake balance (both axles at the friction limit), so the distance is the best case.
- Handling: the linear bicycle model (Gillespie, "Fundamentals of Vehicle Dynamics", ch. 6). Cornering stiffness
  per axle comes from the tyre's slope at its static load. Results: understeer gradient (deg per g),
  characteristic or critical speed, steady yaw-rate gain, and the yaw mode's frequency and damping at a speed.
- Ride: the quarter car, giving body and wheel-hop frequencies and the body's damping ratio.
Rigid body, flat road unless a grade is given, no aerodynamic lift, no driveline inertia beyond a stated factor.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

G = 9.80665
RHO_AIR = 1.204


@dataclass(frozen=True)
class Tyre:
    mu: float = 1.0
    b_long: float = 10.0
    c_long: float = 1.9
    e_long: float = 0.97
    b_lat: float = 10.0  # per radian of slip angle
    c_lat: float = 1.3
    e_lat: float = -1.0
    rated_load: float = 6000.0  # N: the load where cornering stiffness stops growing (load sensitivity)

    @staticmethod
    def magic(x: float, b: float, c: float, d: float, e: float) -> float:
        bx = b * x
        return d * math.sin(c * math.atan(bx - e * (bx - math.atan(bx))))

    def longitudinal(self, slip: float, fz: float) -> float:
        return self.magic(slip, self.b_long, self.c_long, self.mu * fz, self.e_long)

    def lateral(self, alpha: float, fz: float) -> float:
        return self.magic(alpha, self.b_lat, self.c_lat, self.mu * fz, self.e_lat)

    def cornering_stiffness(self, fz: float) -> float:
        """dFy/dalpha at zero slip (N/rad). Load-sensitive like a real tyre (Pacejka's a3 sin(2 atan(Fz/a4))):
        B C mu Fz for light loads, flattening to a peak at the rated load."""
        r = self.rated_load
        return self.b_lat * self.c_lat * self.mu * r / 2 * math.sin(2 * math.atan(fz / r))

    def peak_long(self, fz: float) -> float:
        return self.mu * fz * abs(math.sin(self.c_long * math.pi / 2)) if self.c_long <= 1 else self.mu * fz


@dataclass(frozen=True)
class Vehicle:
    name: str
    mass: float
    wheelbase: float
    cg_height: float
    front_share: float  # static weight on the front axle
    track: float
    drag_area: float  # Cd A, m^2
    rolling: float  # rolling-resistance coefficient
    tyre: Tyre
    drive: str  # "front" | "rear" | "all"
    power: float  # W at the wheels
    max_force: float  # N at the wheels (torque limit); inf when only power and grip limit
    yaw_inertia: float
    mass_factor: float = 1.05  # rotating inertia as an equivalent extra mass share
    powertrain: object = None  # a powertrain.Powertrain: its geared full-load force replaces power and max_force

    @property
    def a(self) -> float:  # CG to front axle
        return self.wheelbase * (1 - self.front_share)

    @property
    def b(self) -> float:  # CG to rear axle
        return self.wheelbase * self.front_share

    def axle_loads(self, accel: float, grade: float = 0.0) -> tuple[float, float]:
        w = self.mass * G * math.cos(grade)
        shift = self.mass * (accel + G * math.sin(grade)) * self.cg_height / self.wheelbase
        return w * self.front_share - shift, w * (1 - self.front_share) + shift

    def road_load(self, v: float, grade: float = 0.0) -> float:
        return (0.5 * RHO_AIR * self.drag_area * v * v + self.rolling * self.mass * G * math.cos(grade)
                + self.mass * G * math.sin(grade))

    def traction_limit(self, accel: float, grade: float = 0.0) -> float:
        ff, fr = self.axle_loads(accel, grade)
        mu = self.tyre.mu
        return mu * {"front": ff, "rear": fr, "all": ff + fr}[self.drive]

    def drive_force(self, v: float, accel_guess: float, grade: float = 0.0) -> tuple[float, str]:
        """Drive force at speed v and which limit sets it."""
        grip = self.traction_limit(accel_guess, grade)
        if self.powertrain is not None:
            f, gear = self.powertrain.wheel_force(v)
            return min([(f, f"engine in gear {gear + 1}"), (grip, "grip")])
        power_f = self.power / max(v, 0.1)
        options = [(power_f, "power"), (self.max_force, "torque"), (grip, "grip")]
        return min(options)

    def acceleration(self, v: float, grade: float = 0.0) -> tuple[float, str]:
        acc, why = 0.0, "power"
        for _ in range(30):  # load transfer depends on the acceleration it allows: fixed-point iteration
            f, why = self.drive_force(v, acc, grade)
            new = (f - self.road_load(v, grade)) / (self.mass * self.mass_factor)
            if abs(new - acc) < 1e-9:
                break
            acc = new
        return acc, why

    def top_speed(self, grade: float = 0.0) -> float:
        lo, hi = 0.1, 200.0
        if self.acceleration(hi, grade)[0] > 0:
            return hi
        if self.acceleration(lo, grade)[0] <= 0:
            return 0.0
        for _ in range(100):
            mid = 0.5 * (lo + hi)
            lo, hi = (mid, hi) if self.acceleration(mid, grade)[0] > 0 else (lo, mid)
        return 0.5 * (lo + hi)

    def accelerate(self, to: float, dt: float = 0.01, grade: float = 0.0):
        """Time and distance from rest to speed `to`; the speed up to which grip limited the launch."""
        t, x, v = 0.0, 0.0, 0.0
        grip_until = 0.0
        while v < to:
            if t > 600:
                return None
            k1, why = self.acceleration(v, grade)
            if why == "grip":
                grip_until = v
            k2 = self.acceleration(v + 0.5 * dt * k1, grade)[0]
            k3 = self.acceleration(v + 0.5 * dt * k2, grade)[0]
            k4 = self.acceleration(v + dt * k3, grade)[0]
            dv = dt * (k1 + 2 * k2 + 2 * k3 + k4) / 6
            if dv <= 0:
                return None
            if v + dv >= to:  # land exactly on the target speed
                frac = (to - v) / dv
                x += v * dt * frac + 0.5 * dv * frac * dt * frac
                t += dt * frac
                v = to
                break
            x += v * dt + 0.5 * dv * dt
            v += dv
            t += dt
        return t, x, grip_until

    def braking_distance(self, v0: float) -> float:
        """Ideal brake balance: deceleration mu g plus drag and rolling help, integrated down to rest."""
        x, v, dt = 0.0, v0, 0.001
        while v > 0:
            dec = self.tyre.mu * G + self.road_load(v) / self.mass
            x += v * dt - 0.5 * dec * dt * dt if v - dec * dt > 0 else v * v / (2 * dec)
            v -= dec * dt
        return x

    def max_grade(self) -> float:
        """Steepest grade (rise/run) the car can start on, from grip and drive force."""
        lo, hi = 0.0, math.pi / 3
        for _ in range(100):
            mid = 0.5 * (lo + hi)
            lo, hi = (mid, hi) if self.acceleration(0.5, mid)[0] > 0 else (lo, mid)
        return math.tan(0.5 * (lo + hi))

    # ---------------------------------------------------------------- handling (bicycle model)
    def cornering(self) -> tuple[float, float]:
        """Axle cornering stiffnesses (N/rad), two tyres per axle at static load."""
        ff, fr = self.axle_loads(0.0)
        return 2 * self.tyre.cornering_stiffness(ff / 2), 2 * self.tyre.cornering_stiffness(fr / 2)

    def understeer_gradient(self) -> float:
        """K in rad per (m/s^2): positive understeer, negative oversteer."""
        cf, cr = self.cornering()
        wf, wr = self.mass * self.front_share, self.mass * (1 - self.front_share)
        return wf / cf - wr / cr

    def yaw_gain(self, v: float) -> float:
        """Steady yaw rate per radian of front-wheel steer."""
        return v / (self.wheelbase + self.understeer_gradient() * v * v)

    def yaw_mode(self, v: float) -> tuple[float, float]:
        """Natural frequency (Hz) and damping ratio of the bicycle model's yaw/sideslip mode at speed v."""
        cf, cr = self.cornering()
        m, iz, a, b = self.mass, self.yaw_inertia, self.a, self.b
        # states (sideslip beta, yaw rate r):  [beta', r'] = A [beta, r]
        a11 = -(cf + cr) / (m * v)
        a12 = -1 - (a * cf - b * cr) / (m * v * v)
        a21 = -(a * cf - b * cr) / iz
        a22 = -(a * a * cf + b * b * cr) / (iz * v)
        tr, det = a11 + a22, a11 * a22 - a12 * a21
        if det <= 0:
            return 0.0, -1.0  # unstable (oversteer above the critical speed)
        wn = math.sqrt(det)
        return wn / (2 * math.pi), -tr / (2 * wn)


def quarter_car(sprung: float, unsprung: float, spring: float, damper: float, tyre_rate: float) -> dict:
    ride_rate = spring * tyre_rate / (spring + tyre_rate)
    body = math.sqrt(ride_rate / sprung) / (2 * math.pi)
    wheel = math.sqrt((spring + tyre_rate) / unsprung) / (2 * math.pi)
    zeta = damper / (2 * math.sqrt(ride_rate * sprung))
    return {"body_hz": body, "wheel_hz": wheel, "damping": zeta, "ride_rate": ride_rate}
