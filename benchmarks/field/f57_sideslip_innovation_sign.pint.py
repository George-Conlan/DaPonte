import pint
u = pint.UnitRegistry()
predicted = 4.0 * u.deg
measured = 0.0 * u.deg
innovation = measured - predicted
print("WRONG" if abs(innovation.to(u.deg).magnitude - 4.0) > 1e-06 else "correct", innovation)
