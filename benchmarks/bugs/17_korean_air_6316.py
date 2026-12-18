cleared = 1500.0     # m, as the controller gave it
altitude = 4500.0    # ft, the altimeter
too_high = altitude > cleared
print("WRONG" if too_high else "correct", "too high:", too_high)
