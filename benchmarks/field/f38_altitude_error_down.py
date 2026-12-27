pos_error_d = -4.0     # m, down: the target is 4 m above
sent = pos_error_d     # the field counts up
print("WRONG" if abs(sent - 4.0) > 1e-06 else "correct", sent)
