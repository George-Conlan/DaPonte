import pint
u = pint.UnitRegistry()
@u.check("[length]", "[length]")
def above_origin(above_home, home):
    return above_home + home
target = 20.0 * u.m
home = 3.0 * u.m
used = above_origin(target, home)
print("WRONG" if abs(used.to(u.m).magnitude - 20.0) > 1e-06 else "correct", used)
