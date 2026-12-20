import math
import pint
u = pint.UnitRegistry()
angle_min = -2.356194490192345 * u.rad
increment = 0.004363323129985824 * u.rad
i = 100
beam = angle_min - increment * i * 180 / math.pi
print("WRONG" if abs(beam.to(u.deg).magnitude - (-110.0)) > 1e-6 else "correct", beam.to(u.deg))
