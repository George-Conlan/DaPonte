pin = {"nominal": 6.0, "tol": 0.05}                   # mm
plated = {"nominal": pin["nominal"], "tol": 0.01}     # the first 0.05 is lost
print("WRONG" if abs(plated["tol"] - 0.06) > 1e-9 else "correct", plated)
