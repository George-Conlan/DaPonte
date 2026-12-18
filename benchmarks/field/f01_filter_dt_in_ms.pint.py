import pint
u = pint.UnitRegistry()
dt = 20.0 * u.ms
tconst = 0.5 * u.s
alpha = (dt / (dt + tconst)).to("")
print("WRONG" if abs(alpha.magnitude - 0.0384615) > 1e-6 else "correct", alpha)
