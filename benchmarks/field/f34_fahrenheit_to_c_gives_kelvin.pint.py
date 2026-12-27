import pint
u = pint.UnitRegistry()
cylinder_head = u.Quantity(212.0, "degF")
reported = cylinder_head.to("degC")
print("WRONG" if abs(reported.to("degC").magnitude - 100.0) > 0.01 else "correct", reported)
