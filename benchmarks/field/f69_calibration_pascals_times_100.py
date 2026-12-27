pressure = 100130.0    # Pa
median = 100000.0
offset = 100 * (pressure - median)    # "convert from hPa to Pa"
print("WRONG" if abs(offset - 130.0) > 1e-06 else "correct", offset)
