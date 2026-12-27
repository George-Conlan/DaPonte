accel_roll_max = 110000.0    # centidegrees/s^2
gravity = 9.80665
jounce = accel_roll_max * gravity    # m/s^4
print("WRONG" if abs(jounce - 188.2742) > 0.001 else "correct", jounce)
