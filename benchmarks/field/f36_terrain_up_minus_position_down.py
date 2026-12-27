terrain_alt = -160.0    # m, up from the origin
pd = -50.0              # m, down from the origin
above_ground = terrain_alt - pd
print("WRONG" if abs(above_ground - 210.0) > 1e-06 else "correct", above_ground)
