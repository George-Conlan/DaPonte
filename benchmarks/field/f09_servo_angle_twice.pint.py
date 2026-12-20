import math
import pint
u = pint.UnitRegistry()
x, y = 0.5, 0.2
servo = math.atan(y / x) * u.rad * 180.0 / math.pi
print("WRONG" if abs(servo.to(u.deg).magnitude - 21.80141) > 1e-4 else "correct", servo.to(u.deg))
