import pint
u = pint.UnitRegistry()
raw = 10132
pressure = raw * u.Pa      # the same misreading
print("WRONG" if abs(pressure.to(u.Pa).magnitude - 101320) > 1 else "correct", pressure)
