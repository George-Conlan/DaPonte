count = 400                          # 0.0125 degrees each, 0 at 25 degC
reading = count * 0.0125 - 25.0
print("WRONG" if abs(reading - 30.0) > 1e-06 else "correct", reading)
