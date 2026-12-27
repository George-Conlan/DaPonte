about_centre = 0.02                     # kg*m^2
about_joint = about_centre + 1.5 * 0.2  # m*d, should be m*d^2
print("WRONG" if abs(about_joint - 0.08) > 0.001 else "correct", about_joint)
