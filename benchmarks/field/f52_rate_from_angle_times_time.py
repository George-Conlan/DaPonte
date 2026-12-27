delta_ang = 0.02    # rad
dt = 0.01           # s
gyro_bias = 0.1     # rad/s
rate = delta_ang * dt - gyro_bias
print("WRONG" if abs(rate - 1.9) > 1e-06 else "correct", rate)
