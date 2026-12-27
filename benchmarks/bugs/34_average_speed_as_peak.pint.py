import pint
u = pint.UnitRegistry()
angle, duration, servo_max = 60.0 * u.degree, 1.5 * u.s, 50.0 * u.degree / u.s
average = angle / duration
print("WRONG" if average <= servo_max else "correct", "accepted at", average, "but it starts and ends at rest, so its peak is higher")
