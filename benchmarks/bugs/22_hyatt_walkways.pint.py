import pint
u = pint.UnitRegistry()
floor_load = 20300.0 * u.force_pound
on_upper_connection = floor_load
print("correct" if on_upper_connection > 40000 * u.force_pound else "WRONG", on_upper_connection)
