latitude = 0.5       # rad
saved = latitude     # the column is in degrees
print("WRONG" if abs(saved - 28.6478898) > 1e-06 else "correct", saved)
