mains = 325.0                           # V, peak
power = mains**2 / 53.0
print("correct" if power < 1100 else "WRONG", round(power))
