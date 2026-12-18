dipped = 7682.0     # L
density = 1.77      # lb/L, used as if kg/L
needed = 22300.0    # kg
to_add = (needed - dipped * density) / density   # litres to add, as worked out that day
print("WRONG" if abs(to_add - 20090) > 5 else "correct", round(to_add), "L")
