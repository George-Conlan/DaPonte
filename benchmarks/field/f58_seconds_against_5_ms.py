def ms(x):
    return x * 1000     # the literal 5_ms, in microseconds
dt = 0.02               # s
update = dt > ms(5)
print("correct" if update == True else "WRONG", update)
