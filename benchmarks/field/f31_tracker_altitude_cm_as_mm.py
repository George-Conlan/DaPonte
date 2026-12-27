current_alt = 12000    # cm
sent = current_alt     # millimetres, says the comment beside it
print("WRONG" if abs(sent - 120000.0) > 1e-06 else "correct", sent)
