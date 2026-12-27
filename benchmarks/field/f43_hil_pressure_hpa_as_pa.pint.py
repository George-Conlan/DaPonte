import pint
u = pint.UnitRegistry()
@u.check("[pressure]")
def indicated_airspeed(q):
    return (2 * q / (1.225 * u.kg / u.m**3)) ** 0.5
diff_pressure = 2.45 * u.hPa
ias = indicated_airspeed(diff_pressure)
print("WRONG" if abs(ias.to(u.m / u.s).magnitude - 20.0) > 1e-06 else "correct", ias)
