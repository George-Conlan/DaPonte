import pint
u = pint.UnitRegistry()
latitude = 0.5 * u.rad
saved = latitude.to(u.deg).magnitude
print("WRONG" if abs(saved - 28.6478898) > 1e-06 else "correct", saved)
