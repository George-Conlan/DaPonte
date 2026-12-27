import pint
u = pint.UnitRegistry()
@u.check("[]", "[time]")
def gyro_bias_variance(p, dt):
    return (p / dt).to(u.rad**2 / u.s**2)
variance = gyro_bias_variance(0.0001 * u.rad**2, 10.0 * u.ms).magnitude
print("WRONG" if abs(variance - 1.0) > 1e-06 else "correct", variance)
