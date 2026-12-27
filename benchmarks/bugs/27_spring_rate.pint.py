import pint
u = pint.UnitRegistry()
push = (2.0 * u.N / u.mm * (0.015 * u.m)).to(u.N)
print("correct" if abs(push.magnitude - 30) < 0.001 else "WRONG", push)
