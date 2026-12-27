def fahrenheit_to_c(v):
    return (v + 459.67) * 0.55556    # kelvin
cylinder_head = 212.0
reported = fahrenheit_to_c(cylinder_head)
print("WRONG" if abs(reported - 100.0) > 0.01 else "correct", reported)
