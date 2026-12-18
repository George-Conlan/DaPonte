error = 150.0      # cm/s, as the controller keeps it
sent = error       # the field is m/s
print("WRONG" if abs(sent - 1.5) > 1e-6 else "correct", sent)
