dt = 20.0       # millis() - last: milliseconds
tconst = 0.5    # seconds
alpha = dt / (dt + tconst)    # 0.976: the filter passes nearly everything
print("WRONG" if abs(alpha - 0.0384615) > 1e-6 else "correct", alpha)
