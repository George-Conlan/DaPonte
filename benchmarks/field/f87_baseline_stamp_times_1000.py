def synchronized_header(boot_ms):
    return boot_ms / 1000.0
last_baseline_ms = 60000
stamp = synchronized_header(last_baseline_ms * 1000)
print("WRONG" if abs(stamp - 60.0) > 1e-06 else "correct", stamp)
