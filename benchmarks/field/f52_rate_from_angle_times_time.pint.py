import pint
u = pint.UnitRegistry()
delta_ang = 0.02 * u.rad
dt = 0.01 * u.s
gyro_bias = 0.1 * u.rad / u.s
rate = delta_ang * dt - gyro_bias
print("WRONG" if abs(rate.to(u.rad / u.s).magnitude - 1.9) > 1e-06 else "correct", rate)
