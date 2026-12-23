"""Mobile-base drivetrains (roadmap item 117): differential, mecanum, omni and swerve kinematics, motor and
traction checks, and odometry error. Part of `std.kinematics` (see std_kinematics.py for the domain hooks).

Body frame: x forward, y left, z up; vx, vy in m/s and wz in rad/s (counter-clockwise seen from above).
Wheel order: front-left, front-right, back-left, back-right (differential: left, right; omni3: front, back-left,
back-right). Wheel speeds are rad/s of the wheel, positive when it drives the robot forward on its side.
Mecanum rollers are ideal 45-degree rollers; every model assumes flat ground and no wheel slip unless stated.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import units

KINDS = {"differential": 2, "mecanum": 4, "omni4": 4, "omni3": 3, "swerve": 4}
G = 9.80665


class DriveError(Exception):
    def __init__(self, code: str, message: str, help: str | None = None):
        super().__init__(message)
        self.code = code
        self.help = help


@dataclass
class DriveVal:
    kind: str
    radius: float  # m
    track: float  # m, left-right wheel spacing (omni3: twice the wheel distance from the centre)
    wheelbase: float  # m, front-back spacing
    mass: float  # kg, whole robot
    motor: object  # MotorVal or None
    ratio: float  # motor turns per wheel turn
    efficiency: float
    friction: float  # traction coefficient
    rolling: float  # rolling resistance coefficient

    @property
    def wheels(self) -> int:
        return KINDS[self.kind]

    def positions(self) -> list:
        """Wheel contact positions (x, y) in the body frame."""
        a, b = self.wheelbase / 2, self.track / 2
        if self.kind == "differential":
            return [(0.0, b), (0.0, -b)]
        if self.kind == "omni3":
            return [(b * math.cos(t), b * math.sin(t)) for t in (0.0, 2 * math.pi / 3, 4 * math.pi / 3)]
        return [(a, b), (a, -b), (-a, b), (-a, -b)]

    def inverse(self, vx: float, vy: float, wz: float) -> list:
        """Wheel speeds (rad/s) for a body velocity."""
        r = self.radius
        if self.kind == "differential":
            if abs(vy) > 1e-12:
                raise DriveError("DRIVE_MOTION_IMPOSSIBLE", "a differential drive cannot move sideways (vy must be 0)",
                                 help="turn and drive, or choose a mecanum, omni or swerve drive")
            b = self.track / 2
            return [(vx - wz * b) / r, (vx + wz * b) / r]
        if self.kind == "mecanum":
            k = (self.wheelbase + self.track) / 2
            return [(vx - vy - k * wz) / r, (vx + vy + k * wz) / r, (vx + vy - k * wz) / r, (vx - vy + k * wz) / r]
        if self.kind == "swerve":
            return [math.hypot(vx - wz * y, vy + wz * x) / r for x, y in self.positions()]
        # omni wheels: each drives along the tangent of its position circle (counter-clockwise positive)
        out = []
        for x, y in self.positions():
            R = math.hypot(x, y)
            t = (-y / R, x / R)  # tangent direction
            out.append((t[0] * vx + t[1] * vy + R * wz) / r)
        return out

    def steer(self, vx: float, vy: float, wz: float) -> list:
        """Swerve module angles (rad from +x) for a body velocity."""
        if self.kind != "swerve":
            raise DriveError("DRIVE_MOTION_IMPOSSIBLE", f"a {self.kind} drive has no steering")
        return [math.atan2(vy + wz * x, vx - wz * y) for x, y in self.positions()]

    def forward(self, w: list) -> tuple:
        """Body velocity (vx, vy, wz) from wheel speeds (least squares for over-determined drives)."""
        import numpy as np

        if len(w) != self.wheels:
            raise DriveError("DRIVE_MOTION_IMPOSSIBLE", f"a {self.kind} drive has {self.wheels} wheels, got {len(w)} speeds")
        if self.kind == "swerve":
            raise DriveError("DRIVE_MOTION_IMPOSSIBLE", "swerve body velocity needs the module angles too")
        if self.kind == "differential":  # two unknowns: vx and wz (it cannot move sideways)
            A = np.array([self.inverse(1, 0, 0), self.inverse(0, 0, 1)]).T
            vx, wz = np.linalg.solve(A, np.array(w))
            return float(vx), 0.0, float(wz)
        A = np.array([self.inverse(1, 0, 0), self.inverse(0, 1, 0), self.inverse(0, 0, 1)]).T  # wheels x 3
        sol, *_ = np.linalg.lstsq(A, np.array(w), rcond=None)
        return tuple(float(x) for x in sol)

    def top_speed(self) -> float | None:
        if self.motor is None or self.motor.max_speed is None:
            return None
        return self.motor.max_speed.n / self.ratio * self.radius

    def check(self, accel: float, speed: float, grade: float) -> tuple[str, list]:
        """('pass'|'fail'|'unknown', lines) for driving straight ahead at this acceleration, speed and grade."""
        lines, status = [], "pass"
        force = self.mass * (accel + G * (math.sin(grade) + self.rolling * math.cos(grade)))
        per = force / self.wheels
        traction = self.friction * self.mass * G * math.cos(grade) / self.wheels
        if per > traction:
            status = "fail"
            lines.append(f"each wheel must push {per:.3g} N but traction allows {traction:.3g} N "
                         f"(friction {self.friction:g}): the wheels would spin")
        else:
            lines.append(f"traction: {per:.3g} N needed per wheel of {traction:.3g} N available")
        if self.motor is None:
            return "unknown", lines + ["no motor model, so torque and speed are unknown"]
        need = per * self.radius / (self.ratio * self.efficiency)
        cont = self.motor.continuous.n
        peak = self.motor.peak.n if self.motor.peak is not None else cont
        if need > peak:
            status = "fail"
            lines.append(f"each motor needs {need:.3g} N m, more than its peak {peak:.3g} N m")
        elif need > cont:
            lines.append(f"each motor needs {need:.3g} N m: above its continuous {cont:.3g} N m (bursts only), "
                         f"within its peak {peak:.3g} N m")
        else:
            lines.append(f"each motor needs {need:.3g} N m of its continuous {cont:.3g} N m")
        top = self.top_speed()
        if top is None:
            status = "unknown" if status == "pass" else status
            lines.append("the motor has no max_speed, so top speed is unknown")
        elif speed > top:
            status = "fail"
            lines.append(f"top speed is {top:.3g} m/s, below the {speed:.3g} m/s asked for")
        else:
            lines.append(f"top speed {top:.3g} m/s covers {speed:.3g} m/s")
        return status, lines

    def odometry(self, distance: float, counts: float, slip: float) -> float:
        """Error bound (m) after driving `distance` straight: one encoder count per wheel plus the slip fraction."""
        quant = 2 * math.pi * self.radius / (counts * self.ratio)
        return quant + slip * distance

    def report(self) -> str:
        top = self.top_speed()
        return (f"{self.kind} drive, {self.wheels} wheels of {self.radius * 2000:.3g} mm, track {self.track * 1000:.4g} mm"
                + (f", wheelbase {self.wheelbase * 1000:.4g} mm" if self.kind not in ("differential", "omni3") else "")
                + f", {self.mass:.3g} kg" + (f", top speed {top:.3g} m/s" if top else ""))

    def daponte_member(self, name: str):
        from .evaluator import Q

        if name == "report":
            return self.report()
        if name == "top_speed":
            return Q(self.top_speed() or 0.0, units.dim(L=1, T=-1), None, units.parse("m/s"))
        if name == "wheels":
            return self.wheels
        raise AttributeError(name)

    def daponte_fmt(self) -> str:
        return f"Drive({self.report()})"

    def daponte_key(self):
        return (self.kind, self.radius, self.track, self.wheelbase, self.mass, self.ratio, self.efficiency,
                self.friction, self.rolling)
