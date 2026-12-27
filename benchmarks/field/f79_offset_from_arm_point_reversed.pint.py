import pint
u = pint.UnitRegistry()
@u.check("[length]", "[length]")
def distance_east(a, b):
    return b - a
craft, armed_at = 30.0 * u.m, 10.0 * u.m
offset = distance_east(craft, armed_at)
print("WRONG" if abs(offset.to(u.m).magnitude - 20.0) > 1e-06 else "correct", offset)
