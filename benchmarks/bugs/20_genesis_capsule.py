def parachute(braking):       # m/s^2, positive while slowing down
    return braking > 3 * 9.81
switch_reads = -300.0         # m/s^2 along the axis as it was mounted
print("correct" if parachute(switch_reads) else "WRONG", "parachute stays shut")
