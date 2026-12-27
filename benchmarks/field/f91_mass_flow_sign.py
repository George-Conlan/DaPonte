mass_change = -0.4    # kg/s
arm = 0.5             # m
damping = mass_change * arm**2
print("WRONG" if abs(damping - 0.1) > 1e-06 else "correct", damping)
