import pint
u = pint.UnitRegistry()

def average_speed(distance, duration):
    return distance / duration

v = average_speed(300 * u.mm, 0 * u.s)   # ZeroDivisionError at run time
print("correct", v)
