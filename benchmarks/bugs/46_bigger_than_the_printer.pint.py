import pint
u = pint.UnitRegistry()
bed, cover = (220.0 * u.mm, 220.0 * u.mm), (320.0 * u.mm, 80.0 * u.mm)
print("WRONG", f"G1 X{cover[0].magnitude} E12.4 ; the bed ends at {bed[0]}")
