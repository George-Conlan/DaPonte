position = -50.0   # m, NED: down
locked = 10.0      # m above the ground
height = 12.0      # m above the ground
setpoint = position + (locked - height)
print("WRONG" if abs(setpoint + 48.0) > 1e-06 else "correct", setpoint)
