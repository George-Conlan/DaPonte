import pint
u = pint.UnitRegistry()
sent = 12.500 * u.s
received = 8041.212 * u.s
delay = received - sent
print("correct" if delay < 1 * u.s else "WRONG", delay)
