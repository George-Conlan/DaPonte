# pint adds nothing here: the values already have the right units, and the rule is not about units
bindings = [("pan", 0), ("tilt", 0)]                  # joint, channel
pulses = {channel: joint for joint, channel in bindings}
print("WRONG" if len(pulses) < 2 else "correct", pulses)
