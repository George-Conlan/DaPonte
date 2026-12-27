consumed_mah = 2000.0
voltage = 11.1
energy = consumed_mah * 1000 * voltage    # "Wh"
print("WRONG" if abs(energy - 22.2) > 1e-06 else "correct", energy)
