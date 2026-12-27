import pint
u = pint.UnitRegistry()
stock, part = (70.0 * u.mm, 40.0 * u.mm), (80.0 * u.mm, 30.0 * u.mm)
print("WRONG", f"G1 X{part[0].magnitude} F600 ; the stock ends at {stock[0]}")
