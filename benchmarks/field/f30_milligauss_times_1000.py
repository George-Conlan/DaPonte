field = 480.0             # milligauss
sent = field * 1000.0     # "gauss"
print("WRONG" if abs(sent - 0.48) > 1e-06 else "correct", sent)
