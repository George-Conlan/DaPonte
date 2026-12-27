def base_from_camera(p):                # mm; the camera is turned 90 deg and 300 mm out
    return (-p[1] + 300.0, p[0])
cup = (300.0, 100.0)                    # in the base's frame
seen = base_from_camera(cup)
print("correct" if abs(seen[0] - 100) < 0.1 and abs(seen[1]) < 0.1 else "WRONG", seen)
