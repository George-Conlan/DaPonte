import pint
u = pint.UnitRegistry()
typed = 262900.0 * u.kg
loaded = 362900.0 * u.kg
ratio = ((typed / loaded) ** 0.5).to("").magnitude
print("correct" if ratio > 0.99 else "WRONG", round(ratio, 3))
