import pint
u = pint.UnitRegistry()
last = {"stick": 0.6, "at": 0.0 * u.s}
def tick(now):
    return last["stick"]
motor = tick(now=2.0 * u.s)
print("WRONG" if motor != 0 else "correct", "motor at", motor, "two seconds after the radio went quiet")
