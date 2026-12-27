import pint
u = pint.UnitRegistry()
@u.check("[power]")
def breaker(load):
    return (load / (230 * u.V)).to(u.A)
print("WRONG", breaker(12.0 * u.kWh))
