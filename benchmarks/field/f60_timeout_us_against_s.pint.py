import pint
u = pint.UnitRegistry()
since_motion = 500000.0 * u.us
timeout = 2.0 * u.s
expired = bool(since_motion > timeout)
print("correct" if expired == False else "WRONG", expired)
