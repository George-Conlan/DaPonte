import pint
u = pint.UnitRegistry()
hil_lat = -353632620 * 1e-7 * u.deg
published = hil_lat.to(u.deg).magnitude
print("WRONG" if abs(published + 35.363262) > 1e-06 else "correct", published)
