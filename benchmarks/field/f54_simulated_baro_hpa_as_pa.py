abs_pressure = 1013.25     # hPa
stored = abs_pressure      # the field is in Pa
print("WRONG" if abs(stored - 101325.0) > 1e-06 else "correct", stored)
