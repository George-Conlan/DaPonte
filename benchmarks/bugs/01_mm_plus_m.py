upper_arm = 160      # mm
tool_offset = 0.02   # m, copied from a datasheet
reach = upper_arm + tool_offset          # intended: 180 mm
print("WRONG" if abs(reach - 180) > 1e-6 else "correct", reach)
