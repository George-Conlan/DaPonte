import pint
u = pint.UnitRegistry()
position = -50.0 * u.m
locked = 10.0 * u.m
height = 12.0 * u.m
setpoint = position + (locked - height)
print("WRONG" if abs(setpoint.to(u.m).magnitude + 48.0) > 1e-06 else "correct", setpoint)
