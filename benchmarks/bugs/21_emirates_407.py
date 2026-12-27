typed = 262900.0    # kg
loaded = 362900.0   # kg
ratio = (typed / loaded) ** 0.5
print("correct" if ratio > 0.99 else "WRONG", round(ratio, 3))
