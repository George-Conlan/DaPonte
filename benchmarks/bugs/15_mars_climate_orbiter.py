impulse = 1.6     # lbf*s, from the ground software's file
mass = 338.0      # kg
dv = impulse / mass   # read as N*s: 4.45 times too small
print("WRONG" if abs(dv - 0.021057) > 1e-6 else "correct", dv)
