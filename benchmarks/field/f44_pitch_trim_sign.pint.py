import pint
u = pint.UnitRegistry()
stick = 0.5
pitch_max = 45.0 * u.deg
trim = 3.0 * u.deg
pitch_sp = -stick * pitch_max - trim
print("WRONG" if abs(pitch_sp.to(u.deg).magnitude + 19.5) > 1e-06 else "correct", pitch_sp)
