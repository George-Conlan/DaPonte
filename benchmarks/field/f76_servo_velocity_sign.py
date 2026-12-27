kd = 2.0              # N*m*s
wanted = 1.0          # rad/s
position_term = 0.0
push = position_term - kd * wanted
print("WRONG" if abs(push - 2.0) > 1e-06 else "correct", push)
