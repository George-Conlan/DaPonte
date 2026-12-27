s_acc = 45       # cm/s
stored = s_acc   # the field is in m/s
print("WRONG" if abs(stored - 0.45) > 1e-06 else "correct", stored)
