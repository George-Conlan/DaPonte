import pint
u = pint.UnitRegistry()
wz = 20.0 * u.deg / u.s
gyro_z = -wz
print("WRONG" if abs(gyro_z.to(u.deg / u.s).magnitude - 20.0) > 1e-06 else "correct", gyro_z)
