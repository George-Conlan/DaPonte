import pint
u = pint.UnitRegistry()
max_pitch = 45.0 * u.deg
wanted = 60.0 * u.deg
command = min(wanted, max_pitch)
print("WRONG" if abs(command.to(u.deg).magnitude - 45.0) > 1e-06 else "correct", command)
