import pint
u = pint.UnitRegistry()
@u.check("[length]/[time]")
def descend(rate):
    return -rate
climb = descend(3.3 * u.degree)
print("WRONG", climb)
