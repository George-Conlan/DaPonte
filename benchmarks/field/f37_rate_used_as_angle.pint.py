import pint
u = pint.UnitRegistry()
brake_rate = 8.0 * u.deg / u.s
pilot_roll = 5.0 * u.deg
braking = bool(pilot_roll < 2 * brake_rate)
print("correct" if braking == False else "WRONG", braking)
