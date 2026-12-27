altitude = 500.0     # m
geoid = -30.0        # m
sent = altitude * 1e3 + geoid    # mm
print("WRONG" if abs(sent - 470000.0) > 1e-06 else "correct", sent)
