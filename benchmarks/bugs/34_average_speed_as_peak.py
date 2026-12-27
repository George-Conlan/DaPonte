angle, duration, servo_max = 60.0, 1.5, 50.0      # deg, s, deg/s
average = angle / duration
print("WRONG" if average <= servo_max else "correct", "accepted at", average, "but it starts and ends at rest, so its peak is higher")
