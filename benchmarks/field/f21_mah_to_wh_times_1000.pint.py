import pint
u = pint.UnitRegistry()
consumed = 2000.0 * u.mA * u.hour
voltage = 11.1 * u.V
energy = consumed * voltage
print("WRONG" if abs(energy.to(u.watt_hour).magnitude - 22.2) > 1e-06 else "correct", energy)
