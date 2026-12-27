import pint
u = pint.UnitRegistry()
cylinder_head = 373.15 * u.K
sent = cylinder_head.to("degC").magnitude
print("WRONG" if abs(sent - 100.0) > 1e-06 else "correct", sent)
