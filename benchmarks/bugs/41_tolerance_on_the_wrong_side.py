shaft = {"nominal": 10.0, "plus": 0.02, "minus": 0.0}      # mm
biggest = shaft["nominal"] + shaft["plus"]
print("correct" if biggest < 10.005 else "WRONG", biggest)
