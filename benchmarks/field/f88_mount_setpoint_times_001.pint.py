import pint
u = pint.UnitRegistry()
commanded = 20.0 * u.deg
measured = 20.0 * u.deg
error = commanded - measured
print("WRONG" if abs(error.to(u.deg).magnitude - 0.0) > 1e-06 else "correct", error)
