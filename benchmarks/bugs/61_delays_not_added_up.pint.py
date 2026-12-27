import pint
u = pint.UnitRegistry()
delays = {"glove": 4.0 * u.ms, "retarget": 9.0 * u.ms, "servo bus": 6.0 * u.ms}
limit = 15.0 * u.ms
fast_enough = all(d < limit for d in delays.values())
print("WRONG" if fast_enough else "correct", "passed, though they add up to", sum(delays.values()))
