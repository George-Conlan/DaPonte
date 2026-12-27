thrust_setpoint = 0.6              # 0..1, up
thrust_body_z = thrust_setpoint    # body z points down
print("WRONG" if abs(thrust_body_z + 0.6) > 1e-06 else "correct", thrust_body_z)
