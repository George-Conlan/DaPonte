import pint
u = pint.UnitRegistry()
def base_from_camera(p):
    return (-p[1] + 300.0 * u.mm, p[0])
cup = (300.0 * u.mm, 100.0 * u.mm)
seen = base_from_camera(cup)
print("correct" if abs(seen[0] - 100 * u.mm) < 0.1 * u.mm and abs(seen[1]) < 0.1 * u.mm else "WRONG", seen)
