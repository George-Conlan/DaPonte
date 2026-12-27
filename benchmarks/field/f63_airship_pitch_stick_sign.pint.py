import pint
u = pint.UnitRegistry()
stick_pitch = 0.4 * u.dimensionless
torque_y = stick_pitch
print("WRONG" if abs(torque_y.to("").magnitude + 0.4) > 1e-06 else "correct", torque_y)
