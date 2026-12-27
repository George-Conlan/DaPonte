hil_lat = -353632620    # deg * 1e7
published = hil_lat     # the field is in degrees
print("WRONG" if abs(published + 35.363262) > 1e-06 else "correct", published)
