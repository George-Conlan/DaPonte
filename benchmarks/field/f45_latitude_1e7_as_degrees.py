hil_lat = 473977420      # deg * 1e7
lat = hil_lat / 1e7
reference = hil_lat      # map_projection_init takes degrees
print("WRONG" if abs(reference - 47.397742) > 1e-06 else "correct", reference)
