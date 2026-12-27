import pint
u = pint.UnitRegistry()
mos = u.Quantity(60.0, "degC")
sent = mos.to(u.K).magnitude
print("WRONG" if abs(sent - 333.15) > 1e-06 else "correct", sent)
