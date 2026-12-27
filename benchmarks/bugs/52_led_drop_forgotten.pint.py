import pint
u = pint.UnitRegistry()
resistor = 5.0 * u.V / (10 * u.mA)
current = ((5.0 - 2.0) * u.V / resistor).to(u.mA)
print("correct" if abs(current - 10 * u.mA) < 0.5 * u.mA else "WRONG", current)
