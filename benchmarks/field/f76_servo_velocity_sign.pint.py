import pint
u = pint.UnitRegistry()
kd = 2.0 * u.N * u.m * u.s
wanted = 1.0 * u.rad / u.s
position_term = 0.0 * u.N * u.m
push = position_term - kd * wanted
print("WRONG" if abs(push.to(u.N * u.m).magnitude - 2.0) > 1e-06 else "correct", push)
