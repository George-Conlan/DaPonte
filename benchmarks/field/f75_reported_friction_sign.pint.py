import pint
u = pint.UnitRegistry()
on_a = 5.0 * u.N
reported_on_b = on_a
print("WRONG" if abs(reported_on_b.to(u.N).magnitude + 5.0) > 1e-06 else "correct", reported_on_b)
