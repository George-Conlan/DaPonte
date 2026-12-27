import pint
u = pint.UnitRegistry()
thrust_setpoint = 0.6 * u.dimensionless
thrust_body_z = thrust_setpoint
print("WRONG" if abs(thrust_body_z.to("").magnitude + 0.6) > 1e-06 else "correct", thrust_body_z)
