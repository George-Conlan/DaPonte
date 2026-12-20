def sample(t):            # t: seconds into the trajectory
    return 0.2 * t        # rad
started = 1700000000.0    # time.time()
now = 1700000002.5
reset_to = sample(now)    # the bug: absolute time
print("WRONG" if abs(reset_to - 0.5) > 1e-6 else "correct", reset_to)
