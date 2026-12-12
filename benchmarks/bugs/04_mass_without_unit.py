def gravity_torque(mass_kg, arm_m):
    return mass_kg * 9.81 * arm_m

load = gravity_torque(84, 0.2)   # 84 meant grams; intended 0.165 N*m
print("WRONG" if abs(load - 0.1648) > 1e-3 else "correct", load)
