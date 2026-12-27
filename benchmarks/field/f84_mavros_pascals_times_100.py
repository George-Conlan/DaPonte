MILLIBAR_TO_PASCAL = 100.0
abs_pressure = 98000.0      # Pa
published = abs_pressure * MILLIBAR_TO_PASCAL
print("WRONG" if abs(published - 98000.0) > 1e-06 else "correct", published)
