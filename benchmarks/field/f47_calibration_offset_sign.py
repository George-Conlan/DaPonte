x = 30.0       # sample
offset = 5.0
length = 50.0
slope = -(x + offset) / length
print("WRONG" if abs(slope + 0.5) > 1e-06 else "correct", slope)
