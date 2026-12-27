SPEED_0 = 10          # cm/s when it was written
vel_right = 2.5       # m/s now
slow = abs(vel_right) <= SPEED_0
print("correct" if slow == False else "WRONG", slow)
