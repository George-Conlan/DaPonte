def under_limit(load_torque):     # N*m
    return load_torque < 0.5

work = 0.3                       # J (energy, not torque)
ok = under_limit(work)           # accepted without complaint
print("WRONG", "energy accepted as torque:", ok)
