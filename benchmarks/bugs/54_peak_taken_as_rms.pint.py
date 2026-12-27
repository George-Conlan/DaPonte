import pint
u = pint.UnitRegistry()
mains = 325.0 * u.V
power = (mains**2 / (53.0 * u.ohm)).to(u.W)
print("correct" if power < 1100 * u.W else "WRONG", power)
