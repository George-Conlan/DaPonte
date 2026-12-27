bindings = [("pan", 0), ("tilt", 0)]                  # joint, channel
pulses = {channel: joint for joint, channel in bindings}
print("WRONG" if len(pulses) < 2 else "correct", pulses)
