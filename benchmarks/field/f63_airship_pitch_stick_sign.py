stick_pitch = 0.4         # nose down
torque_y = stick_pitch    # positive is nose up
print("WRONG" if abs(torque_y + 0.4) > 1e-06 else "correct", torque_y)
