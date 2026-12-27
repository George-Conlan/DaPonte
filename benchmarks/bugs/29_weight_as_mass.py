def hold_force(load):         # kg
    return load * 9.81
grip = hold_force(20.0)       # the datasheet says 20 N
print("WRONG" if abs(grip - 20) > 1 else "correct", grip)
