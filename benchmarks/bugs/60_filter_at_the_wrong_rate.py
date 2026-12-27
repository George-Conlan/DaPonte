from math import exp, pi
RATE = 100.0                            # Hz, what the filter was designed for
a = 1 - exp(-2 * pi * 5.0 / RATE)       # 5 Hz low-pass
actual_rate = 400.0
cutoff = a * actual_rate / (2 * pi)     # Hz, roughly
print("correct" if cutoff < 7 else "WRONG", round(cutoff, 1), "Hz instead of 5")
