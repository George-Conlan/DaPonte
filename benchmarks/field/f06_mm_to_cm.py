reported = 152400      # mm
alt_cm = reported * 10 # "convert mm to cm"
print("WRONG" if abs(alt_cm - 15240) > 1e-6 else "correct", alt_cm)
