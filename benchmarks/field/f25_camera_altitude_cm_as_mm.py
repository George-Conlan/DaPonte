loc_alt = 58400     # cm
sent = loc_alt      # the field is in mm
print("WRONG" if abs(sent - 584000.0) > 1e-06 else "correct", sent)
