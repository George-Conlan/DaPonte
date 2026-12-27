import pint
u = pint.UnitRegistry()
sensor = u.Quantity(22.0, "degC")
sent = sensor.to(u.K).magnitude
print("WRONG" if abs(sent - 295.15) > 1e-06 else "correct", sent)
