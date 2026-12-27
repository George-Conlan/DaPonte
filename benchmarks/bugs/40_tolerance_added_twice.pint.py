import pint
u = pint.UnitRegistry()
pin = {"nominal": 6.0 * u.mm, "tol": 0.05 * u.mm}
plated = {"nominal": pin["nominal"], "tol": 0.01 * u.mm}      # the first 0.05 is lost
print("WRONG" if abs(plated["tol"] - 0.06 * u.mm) > 1e-9 * u.mm else "correct", plated)
