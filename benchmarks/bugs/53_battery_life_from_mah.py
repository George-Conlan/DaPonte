battery, load = 2.0, 1.5                # Ah, W
life = battery / load                   # "hours"
print("WRONG" if abs(life - 4.93) > 0.01 else "correct", life)
