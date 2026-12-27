cylinder_head = 373.15    # K
sent = cylinder_head      # the field is in degC
print("WRONG" if abs(sent - 100.0) > 1e-06 else "correct", sent)
