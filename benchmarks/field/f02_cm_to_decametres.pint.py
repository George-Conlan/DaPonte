import pint
u = pint.UnitRegistry()
to_waypoint = 250000 * u.cm
field = (to_waypoint / (10 * u.m)).to("")
print("WRONG" if abs(field.magnitude - 250.0) > 1e-6 else "correct", field)
