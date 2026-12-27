def kelvin_to_c(t):
    return t - 273.15
raw = 14908
reading = kelvin_to_c(raw) * 0.02
print("WRONG" if abs(reading - 25.01) > 0.001 else "correct", reading)
