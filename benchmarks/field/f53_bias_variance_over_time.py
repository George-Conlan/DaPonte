def gyro_bias_variance(p, dt):    # rad^2/s^2
    return p / dt
variance = gyro_bias_variance(0.0001, 0.01)
print("WRONG" if abs(variance - 1.0) > 1e-06 else "correct", variance)
