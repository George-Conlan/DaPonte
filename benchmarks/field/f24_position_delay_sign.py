position = 100.0   # m
velocity = 10.0    # m/s
delay = 0.2        # s
now = position - velocity * delay
print("WRONG" if abs(now - 102.0) > 1e-06 else "correct", now)
