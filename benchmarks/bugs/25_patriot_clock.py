tick = int(0.1 * 2**21) / 2**21       # s, 0.1 cut to the register's bits
ticks = 3600000                        # 100 hours
error = abs(ticks * tick - 360000.0)
print("correct" if error < 0.1 else "WRONG", round(error, 3), "s")
