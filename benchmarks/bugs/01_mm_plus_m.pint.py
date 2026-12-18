import pint
u = pint.UnitRegistry()
upper_arm = 160 * u.mm
tool_offset = 0.02 * u.m          # copied from a datasheet
reach = upper_arm + tool_offset    # pint converts: 180 mm
print("WRONG" if abs((reach - 180 * u.mm).to(u.mm).magnitude) > 1e-6 else "correct", reach.to(u.mm))
