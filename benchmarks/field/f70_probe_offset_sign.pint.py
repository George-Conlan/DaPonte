import pint
u = pint.UnitRegistry()
wanted_z, real_z = 5.0 * u.mm, 4.8 * u.mm
probe_offset = -1.2 * u.mm
z = wanted_z - real_z + probe_offset
print("WRONG" if abs(z.to(u.mm).magnitude - 1.4) > 1e-06 else "correct", z)
