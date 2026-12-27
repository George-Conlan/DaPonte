import pint
u = pint.UnitRegistry()
def pulse(joint, zero=15.0 * u.degree):
    return 1500 * u.us + (joint + zero) * (1000 * u.us / (90 * u.degree))
p = pulse(90.0 * u.degree)
print("correct" if 500 * u.us <= p <= 2500 * u.us else "WRONG", p, "the servo takes 500 to 2500 us")
