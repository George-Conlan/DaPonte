mos = 60.0      # degC
sent = mos      # the field is in kelvin
print("WRONG" if abs(sent - 333.15) > 1e-06 else "correct", sent)
