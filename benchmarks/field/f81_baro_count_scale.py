compensated = 10121128
pressure = compensated / 256    # Pa
print("WRONG" if abs(pressure - 101211.28) > 0.01 else "correct", pressure)
