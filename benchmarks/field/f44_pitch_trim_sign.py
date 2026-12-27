stick = 0.5
pitch_max = 45.0   # deg
trim = 3.0         # deg
pitch_sp = -stick * pitch_max - trim
print("WRONG" if abs(pitch_sp + 19.5) > 1e-06 else "correct", pitch_sp)
