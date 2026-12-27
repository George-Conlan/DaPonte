plate = {"length": 60.0, "width": 24.0}               # mm, centred on the origin
hole = {"x": 40.0, "y": 0.0, "diameter": 4.0}         # mm, measured from the corner by mistake
print("WRONG", "G-code written for a hole at", hole["x"], "mm; the plate ends at", plate["length"] / 2)
