import pint
u = pint.UnitRegistry()
speed = -0.5 * u.m / u.s
wanted = 4.0 / u.s
tightest = 0.2 * u.m
way = 1 if wanted > 0 / u.s else -1
turn = way * speed / tightest
print("WRONG" if abs(turn.to(1 / u.s).magnitude - 2.5) > 1e-06 else "correct", turn)
