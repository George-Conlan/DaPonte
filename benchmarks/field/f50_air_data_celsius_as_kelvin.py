sensor = 22.0     # degC
sent = sensor     # the field is in kelvin
print("WRONG" if abs(sent - 295.15) > 1e-06 else "correct", sent)
