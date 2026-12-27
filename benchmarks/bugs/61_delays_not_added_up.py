delays = {"glove": 4.0, "retarget": 9.0, "servo bus": 6.0}       # ms
limit = 15.0
fast_enough = all(d < limit for d in delays.values())
print("WRONG" if fast_enough else "correct", "passed, though they add up to", sum(delays.values()), "ms")
