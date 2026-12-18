import pint
u = pint.UnitRegistry()
# a wiring list as a script keeps it: nothing compares the supply with what each part accepts
supply = {"voltage": 6.0 * u.V, "max_current": 2.0 * u.A}
parts = {"servo": {"min": 4.8, "max": 6.6, "draw": 1.5}, "board": {"min": 4.5, "max": 5.5, "draw": 1.0}}
wires = [("supply", "servo"), ("supply", "board")]
print("WRONG", "wired:", wires, "(6 V on a 5.5 V input, 2.5 A from a 2 A supply)")
