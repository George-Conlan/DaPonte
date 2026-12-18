import pint
u = pint.UnitRegistry()
face = 20 * u.mm * 30 * u.mm
too_wide = face > 500 * u.mm       # DimensionalityError at run time
print("WRONG", "area compared with length:", too_wide)
