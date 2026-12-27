vel_ned_z = -3.0      # m/s, down-positive: climbing
sent = vel_ned_z      # the field is up-positive
print("WRONG" if abs(sent - 3.0) > 1e-06 else "correct", sent)
