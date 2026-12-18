to_waypoint = 250000    # cm
field = to_waypoint / 10   # meant decametres
print("WRONG" if abs(field - 250.0) > 1e-6 else "correct", field)
