# pint adds nothing here: the values already have the right units, and the rule is not about units
wires = [("supply.out", "sensor.vcc"), ("supply.out", "sensor.rx"), ("supply.gnd", "board.gnd"), ("supply.gnd", "sensor.gnd")]
print("WRONG", wires)
