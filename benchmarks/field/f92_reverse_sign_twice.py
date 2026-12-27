sign = -1
speed = -0.3        # m/s, reversing
curvature = 0.5     # 1/m
turn = sign * speed * curvature
print("WRONG" if abs(turn + 0.15) > 1e-06 else "correct", turn)
