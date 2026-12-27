import pint
u = pint.UnitRegistry()
terrain_alt = -160.0 * u.m
pd = -50.0 * u.m
above_ground = terrain_alt - pd
print("WRONG" if abs(above_ground.to(u.m).magnitude - 210.0) > 1e-06 else "correct", above_ground)
