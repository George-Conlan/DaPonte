import pint
u = pint.UnitRegistry()
speed_0 = 10 * u.cm / u.s
vel_right = 2.5 * u.m / u.s
slow = bool(abs(vel_right) <= speed_0)
print("correct" if slow == False else "WRONG", slow)
