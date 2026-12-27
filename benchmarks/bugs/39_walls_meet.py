l, w, h, t = 30.0, 20.0, 8.0, 5.0                     # mm
inside = (l - 2*t) * (w - 2*t) * (h - 2*t)
print("WRONG", l * w * h - inside, "mm^3 of plastic, more than the solid block")
