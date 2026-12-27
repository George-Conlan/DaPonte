def init_pos_terrain_D_m(d):
    return d
terrain_d_m = -12.0
kept = init_pos_terrain_D_m(-terrain_d_m)
print("WRONG" if abs(kept + 12.0) > 1e-06 else "correct", kept)
