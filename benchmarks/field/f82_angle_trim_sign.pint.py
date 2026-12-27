import pint
u = pint.UnitRegistry()
wanted, attitude, trim = 10.0 * u.deg, 4.0 * u.deg, 1.0 * u.deg
error = wanted - (attitude + trim)
print("WRONG" if abs(error.to(u.deg).magnitude - 7.0) > 1e-06 else "correct", error)
