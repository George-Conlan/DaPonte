wz = 20.0        # deg/s, about down
gyro_z = -wz     # wanted about down
print("WRONG" if abs(gyro_z - 20.0) > 1e-06 else "correct", gyro_z)
