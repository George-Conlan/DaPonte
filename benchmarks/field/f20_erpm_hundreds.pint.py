import pint
u = pint.UnitRegistry()
count = 84
poles = 28
speed = count * poles * u.rpm
print("WRONG" if abs(speed.to(u.rpm).magnitude - 600.0) > 1e-06 else "correct", speed)
