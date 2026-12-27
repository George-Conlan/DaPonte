tiltmax_lnd = 12.0      # deg, the parameter
tilt = 0.5              # rad
allowed = tilt <= tiltmax_lnd
print("correct" if allowed == False else "WRONG", allowed)
