import pint
u = pint.UnitRegistry()
board_io = 5.0 * u.V
sensor_rx_max = 3.6 * u.V     # from the datasheet; nothing below reads it
wires = [("board.io", "sensor.rx", board_io)]
print("WRONG", wires)
