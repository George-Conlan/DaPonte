import pint
u = pint.UnitRegistry()
kp = 3.0 * u.N * u.m / u.rad
target, measured = 30 * u.degree, 20 * u.degree
push = (kp * (measured - target)).to(u.N * u.m)
print("correct" if push.magnitude > 0 else "WRONG", push)
