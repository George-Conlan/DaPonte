import pint
u = pint.UnitRegistry()
@u.check("[mass]")
def hold_force(load):
    return (load * u.standard_gravity).to(u.N)
grip = hold_force(20.0 * u.N)
print("WRONG", grip)
