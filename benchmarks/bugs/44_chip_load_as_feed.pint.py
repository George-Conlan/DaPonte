import pint
u = pint.UnitRegistry()
@u.check("[length]", "[speed]")
def drill(depth, feed):
    return f"G1 Z-{depth.to(u.mm).magnitude} F{feed.to(u.mm / u.minute).magnitude}"
print("WRONG", drill(6.0 * u.mm, 0.05 * u.mm))
