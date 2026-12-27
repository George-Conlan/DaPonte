import pint
u = pint.UnitRegistry()
sign = -1
speed = -0.3 * u.m / u.s
curvature = 0.5 / u.m
turn = sign * speed * curvature
print("WRONG" if abs(turn.to(1 / u.s).magnitude + 0.15) > 1e-06 else "correct", turn)
