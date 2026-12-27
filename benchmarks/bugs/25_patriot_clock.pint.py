import pint
u = pint.UnitRegistry()
tick = int(0.1 * 2**21) / 2**21 * u.s
ticks = 3600000
error = abs(ticks * tick - 100 * u.hour).to(u.s)
print("correct" if error < 0.1 * u.s else "WRONG", error)
