pos_target = 1500.0    # cm
logged = pos_target    # the field is in m
print("WRONG" if abs(logged - 15.0) > 1e-06 else "correct", logged)
