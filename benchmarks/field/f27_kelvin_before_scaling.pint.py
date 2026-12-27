import pint
u = pint.UnitRegistry()
raw = 14908
reading = (raw * u.K).to("degC") * 0.02
print("WRONG" if abs(reading.to("degC").magnitude - 25.01) > 0.001 else "correct", reading)
