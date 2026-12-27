import pint
u = pint.UnitRegistry()
plate = {"length": 60.0 * u.mm, "width": 24.0 * u.mm}
hole = {"x": 40.0 * u.mm, "y": 0.0 * u.mm, "diameter": 4.0 * u.mm}
print("WRONG", "G-code written for a hole at", hole["x"], "; the plate ends at", plate["length"] / 2)
