raw = 10132
pressure = raw    # "Pa"
print("WRONG" if abs(pressure - 101320) > 1 else "correct", pressure)
