import pint
u = pint.UnitRegistry()
vel_ned_z = -3.0 * u.m / u.s
sent = vel_ned_z
print("WRONG" if abs(sent.to(u.m / u.s).magnitude - 3.0) > 1e-06 else "correct", sent)
