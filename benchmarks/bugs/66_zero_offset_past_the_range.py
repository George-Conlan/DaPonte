def pulse(joint, zero=15.0):                          # degrees -> microseconds
    return 1500 + (joint + zero) * 1000 / 90
p = pulse(90.0)
print("correct" if 500 <= p <= 2500 else "WRONG", round(p), "us, the servo takes 500 to 2500")
