reference = 0.10    # mm
corner = 0.25       # mm, higher
deviation = reference - corner
print("WRONG" if abs(deviation - 0.15) > 1e-06 else "correct", deviation)
