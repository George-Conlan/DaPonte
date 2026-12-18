import pint
u = pint.UnitRegistry()
dipped = 7682.0 * u.L
density = 1.77 * u.lb / u.L
needed = 22300.0 * u.kg
to_add = ((needed - dipped * density) / (0.803 * u.kg / u.L)).to(u.L)
print("WRONG" if abs(to_add.magnitude - 20090) > 5 else "correct", to_add)
