import pint
u = pint.UnitRegistry()
room = u.Quantity(20.0, u.degC)
rise = u.Quantity(30.0, u.degC)
hot = room + rise        # OffsetUnitCalculusError at run time
print("WRONG", hot)
