gnss = 1700000018000000    # us
leap = 18                  # s
utc = (gnss - leap + 9) / 1e6
print("WRONG" if abs(utc - 1700000009.0) > 0.001 else "correct", utc)
