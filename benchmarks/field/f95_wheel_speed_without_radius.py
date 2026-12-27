def update_from_velocity(left, right):     # m travelled by each wheel
    return (left + right) / 2
feedback = 10.0      # rad/s
period = 0.01        # s
travelled = update_from_velocity(feedback * period, feedback * period)
print("WRONG" if abs(travelled - 0.005) > 1e-06 else "correct", travelled)
