import pint
u = pint.UnitRegistry()
origin_rise = 10.0 * u.m
reported_jump = -origin_rise
print("WRONG" if abs(reported_jump.to(u.m).magnitude - 10.0) > 1e-06 else "correct", reported_jump)
