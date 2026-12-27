import pint
u = pint.UnitRegistry()
delay = (1000.0 * u.ohm * 10 * u.mF).to(u.s)
print("correct" if delay < 20 * u.ms else "WRONG", delay)
