import math
import pint
u = pint.UnitRegistry()
offset = 0.1                       # radians, the unit left off
shoulder = 30 * u.deg + offset     # intended 30 deg + 5.73 deg
print("WRONG" if abs(shoulder.to(u.deg).magnitude - (30 + math.degrees(0.1))) > 1e-6 else "correct", shoulder)
