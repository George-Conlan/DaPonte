board_io = 1.8          # V
sensor_max = 5.5        # V
print("WRONG" if board_io <= sensor_max else "correct", "within the maximum, so it was taken as safe; it never reads as on")
