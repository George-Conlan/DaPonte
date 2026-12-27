now_us = 5000000
now_ms = 5000
step = 20                          # tens of ms
next_toggle = (now_ms + 10 * step) / 1e6    # compared with microseconds; here in s
print("WRONG" if abs(next_toggle - 5.2) > 1e-06 else "correct", next_toggle)
