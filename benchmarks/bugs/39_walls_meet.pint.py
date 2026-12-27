import pint
u = pint.UnitRegistry()
l, w, h, t = 30.0 * u.mm, 20.0 * u.mm, 8.0 * u.mm, 5.0 * u.mm
inside = (l - 2*t) * (w - 2*t) * (h - 2*t)
print("WRONG", l * w * h - inside, "of plastic, more than the solid block")
