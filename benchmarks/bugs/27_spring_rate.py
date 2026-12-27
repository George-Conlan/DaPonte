rate = 2.0          # N/mm
travel = 0.015      # m
push = rate * travel
print("correct" if abs(push - 30) < 0.001 else "WRONG", push)
