def descend(dial):            # vertical speed mode: hundreds of ft/min
    return -dial * 100.0
climb = descend(33)           # meant: 3.3 degrees
print("WRONG" if abs(climb + 800) > 50 else "correct", climb, "ft/min")
