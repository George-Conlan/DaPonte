import pint
u = pint.UnitRegistry()
pos_error_d = -4.0 * u.m
sent = pos_error_d
print("WRONG" if abs(sent.to(u.m).magnitude - 4.0) > 1e-06 else "correct", sent)
