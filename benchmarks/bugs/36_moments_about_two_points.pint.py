import pint
u = pint.UnitRegistry()
at_wrist = {"fz": -10.0 * u.N, "my": 0.0 * u.N * u.m}     # about the wrist, 0.3 m from the base
at_base = {"fz": -5.0 * u.N, "my": 0.0 * u.N * u.m}       # about the base
total_my = at_wrist["my"] + at_base["my"]
print("WRONG" if abs(total_my.to(u.N * u.m).magnitude - 3.0) > 0.01 else "correct", total_my)
