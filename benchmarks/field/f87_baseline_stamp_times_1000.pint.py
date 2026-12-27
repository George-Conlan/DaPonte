import pint
u = pint.UnitRegistry()
@u.check("[time]")
def synchronized_header(boot):
    return boot.to(u.s).magnitude
last_baseline = 60000.0 * u.ms
stamp = synchronized_header(last_baseline)
print("WRONG" if abs(stamp - 60.0) > 1e-06 else "correct", stamp)
