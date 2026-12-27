def reset_yaw(variance):       # rad^2
    return variance
heading_accuracy = 0.1         # rad
used = reset_yaw(heading_accuracy)
print("WRONG" if abs(used - 0.01) > 1e-06 else "correct", used)
