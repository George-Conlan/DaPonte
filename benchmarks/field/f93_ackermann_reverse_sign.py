speed = -0.5       # m/s, reversing
wanted = 4.0       # rad/s
tightest = 0.2     # m
way = 1 if wanted > 0 else -1
turn = way * speed / tightest
print("WRONG" if abs(turn - 2.5) > 1e-06 else "correct", turn)
