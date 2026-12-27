origin_rise = 10.0               # m
reported_jump = -origin_rise     # of z, down
print("WRONG" if abs(reported_jump - 10.0) > 1e-06 else "correct", reported_jump)
