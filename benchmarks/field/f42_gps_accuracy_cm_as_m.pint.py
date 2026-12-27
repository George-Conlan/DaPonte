import pint
u = pint.UnitRegistry()
s_acc = 45.0 * u.cm / u.s
stored = s_acc.to(u.m / u.s).magnitude
print("WRONG" if abs(stored - 0.45) > 1e-06 else "correct", stored)
