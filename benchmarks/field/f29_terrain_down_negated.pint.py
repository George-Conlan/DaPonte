import pint
u = pint.UnitRegistry()
@u.check("[length]")
def init_pos_terrain(d):
    return d
terrain_d = -12.0 * u.m
kept = init_pos_terrain(-terrain_d)
print("WRONG" if abs(kept.to(u.m).magnitude + 12.0) > 1e-06 else "correct", kept)
