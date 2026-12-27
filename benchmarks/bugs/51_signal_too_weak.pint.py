import pint
u = pint.UnitRegistry()
board_io = 1.8 * u.V
sensor_max = 5.5 * u.V
print("WRONG" if board_io <= sensor_max else "correct", "within the maximum, so it was taken as safe; it never reads as on")
