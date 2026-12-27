rel_alt = 2500    # cm, from get_alt_cm()
sent = rel_alt    # the field is in m
print("WRONG" if abs(sent - 25.0) > 1e-06 else "correct", sent)
