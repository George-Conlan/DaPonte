wanted_z, real_z = 5.0, 4.8    # mm
probe_offset = -1.2            # mm, below the nozzle
z = wanted_z - real_z + probe_offset
print("WRONG" if abs(z - 1.4) > 1e-06 else "correct", z)
