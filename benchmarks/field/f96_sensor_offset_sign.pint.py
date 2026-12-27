import pint
u = pint.UnitRegistry()
count = 400
reading = count * 0.0125 * u.delta_degC - u.Quantity(25.0, "degC")
print("WRONG" if abs(reading.to("degC").magnitude - 30.0) > 1e-06 else "correct", reading)
