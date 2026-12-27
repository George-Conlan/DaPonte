last = {"stick": 0.6, "at": 0.0}        # the last packet, s
def tick(now):
    return last["stick"]                # the packet's age is never looked at
motor = tick(now=2.0)
print("WRONG" if motor != 0 else "correct", "motor at", motor, "two seconds after the radio went quiet")
