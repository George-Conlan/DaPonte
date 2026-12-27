baro = 101325.0       # Pa
sent = baro * 100     # "millibar -> pascals"
print("WRONG" if abs(sent - 101325.0) > 1e-06 else "correct", sent)
