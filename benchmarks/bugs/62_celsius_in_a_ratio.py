cold, hot = 20.0, 80.0                  # degC
pressure = 300.0 * hot / cold           # kPa
print("correct" if abs(pressure - 361.4) < 0.1 else "WRONG", pressure)
