import pint
u = pint.UnitRegistry()
tiltmax_lnd = 12.0 * u.deg
tilt = 0.5 * u.rad
allowed = bool(tilt <= tiltmax_lnd)
print("correct" if allowed == False else "WRONG", allowed)
